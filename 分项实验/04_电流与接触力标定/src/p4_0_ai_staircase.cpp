#include "matched_motion.hpp"
#include <bcrypt.h>

#pragma comment(lib, "bcrypt.lib")
#pragma comment(lib, "delayimp.lib")

namespace {
using namespace matched_motion;

constexpr char protocol[] = "Z-P4-0-AI-STAIR-02";
constexpr short adcChannel = 1;
constexpr long siteLower = 0, siteUpper = 25000;
constexpr long contactPulse = 14600;
constexpr long zeroPulse = contactPulse - 270, peakPulse = contactPulse + 5500;
constexpr double stepSpeed = 1.0, stepAcceleration = 20.0;
constexpr double transferSpeed = 1.0, transferAcceleration = 20.0;
constexpr double followLimitMax = 500.0, positionMargin = 10.0;
constexpr double adcSaturationV = 9.90;
constexpr double softSpringSafetyAdcV = 2.50;  // Soft spring: approximately 250 gf.
constexpr Ns corePeriod = 50000;
constexpr auto monitorGap = 50ms, sampleWait = 5ms, adcPollPeriod = 10ms;
constexpr auto settleWait = 1500ms, watchCaptureDuration = 2500ms, postCaptureHold = 1000ms;
constexpr auto probeDuration = 2000ms;
constexpr unsigned long watchReadCapacity = 100000UL;
constexpr char watchHeader[] = "frame,card_tick_sdk,encoder_position_raw,current_feedback_raw,"
                              "planner_position_watch,planner_velocity_watch,ai_sdk";
constexpr char adcHeader[] = "sample,host_voltage_begin_us,host_voltage_end_us,host_raw_begin_us,"
                            "host_raw_end_us,voltage_v,adc_raw,voltage_clock_raw,adc_clock_raw,voltage_rc,adc_rc";
constexpr char batchHeader[] = "column,channel_code,host_read_begin_us,host_read_end_us,frames,rc,overflow";

const std::array<TWatchVar, 6> watchChannels{{
    {WATCH_VAR_PRF_LOOP, 1, 1}, {WATCH_VAR_ENC_POS, axis, 1}, {WATCH_VAR_ATL_TORQUE, axis, 1},
    {WATCH_VAR_PRF_POS, axis, 1}, {WATCH_VAR_PRF_VEL, axis, 1}, {WATCH_VAR_AI, adcChannel, 1},
}};
using Columns = std::array<std::vector<double>, watchChannels.size()>;

struct StepSpec {
    int stepIndex;
    const char* direction;
    long targetPulse;
    double nominalForceG;
};

constexpr std::array<StepSpec, 7> softSpringSteps{{
    {1, "start",      zeroPulse,   0.0},
    {2, "ascending",  contactPulse + 1000,  24.0},
    {3, "ascending",  contactPulse + 2500,  60.0},
    {4, "ascending",  contactPulse + 4000,  96.0},
    {5, "ascending",  peakPulse, 132.0},
    {6, "descending", contactPulse + 2500,  60.0},
    {7, "descending", zeroPulse,   0.0},
}};

double stoppingReserve(double followLimit, double smoothPulseMs2) {
    require(std::isfinite(smoothPulseMs2) && smoothPulseMs2 > 0, "Invalid smooth stop deceleration");
    const double velocityPulseMs = std::max(stepSpeed, transferSpeed) * pulsePerMm / 1000;
    return followLimit + positionMargin + velocityPulseMs * monitorGap.count()
           + velocityPulseMs * velocityPulseMs / (2 * smoothPulseMs2);
}

void checkEnvelope(double position, double reserve) {
    require(std::isfinite(position) && std::isfinite(reserve) && reserve > 0 &&
            std::min(position, double(zeroPulse)) - reserve >= siteLower &&
            std::max(position, double(peakPulse)) + reserve <= siteUpper,
            "Insufficient full-path stopping reserve within 0..25000 pulse");
}

bool validVoltage(short rc, double volts, double limit) {
    return rc == 0 && std::isfinite(volts) && std::abs(volts) < adcSaturationV && std::abs(volts) < limit;
}

bool atTail(const State& state, long target) {
    return state.atTailPosition(target) && std::abs(state.planV) <= velocityTol;
}

Tick decodeTick(double value) {
    require(std::isfinite(value) && value == std::trunc(value) &&
            value >= -2147483648.0 && value <= 4294967295.0, "Invalid Watch tick");
    return static_cast<Tick>(static_cast<std::int64_t>(value));
}

std::size_t countDiscontinuities(const Columns& columns, Tick before, Tick after) {
    const auto count = columns.front().size();
    const Tick bracket = after - before;
    require(count >= 2 && count < watchReadCapacity && bracket < 0x80000000u,
            "Invalid Watch frame count or clock bracket");
    for (const auto& column : columns) {
        require(column.size() == count, "Watch column lengths differ");
        require(std::all_of(column.begin(), column.end(), [](double value) { return std::isfinite(value); }),
                "Nonfinite Watch value");
    }
    std::size_t gaps = 0;
    Tick previous = decodeTick(columns.front().front());
    for (std::size_t i = 0; i < count; ++i) {
        const auto tick = decodeTick(columns[0][i]);
        require(tick - before <= bracket, "Watch frame outside card clock bracket");
        if (i && tick - previous != 1) ++gaps;
        previous = tick;
        const auto current = columns[2][i];
        require(current == std::trunc(current) && current >= -32768 && current <= 32767,
                "Invalid signed feedback current");
    }
    return gaps;
}

std::vector<double> parseMeterReadings(std::string line, std::size_t expectedCount) {
    for (auto at = line.find("，"); at != std::string::npos; at = line.find("，", at + 1)) {
        line.replace(at, std::string("，").size(), ",");
    }
    std::vector<double> values;
    std::size_t begin = 0;
    while (true) {
        const auto comma = line.find(',', begin);
        std::istringstream fields(line.substr(begin, comma - begin));
        std::string token;
        require(bool(fields >> token) || (begin == 0 && comma == std::string::npos), "逗号之间缺少读数");
        while (!token.empty()) {
            double value = 0;
            try {
                value = parseNumber(token);
            } catch (const std::exception&) {
                throw std::runtime_error("无效读数「" + token + "」，请输入有限实数");
            }
            require(value >= -50.0 && value <= 2000.0, "读数超出 -50～2000 g");
            values.push_back(value);
            if (!(fields >> token)) break;
        }
        if (comma == std::string::npos) break;
        begin = comma + 1;
    }
    require(values.size() == expectedCount, "读数数量错误，须提供恰好 7 个读数");
    return values;
}

void printPlan(std::ostream& out) {
    out << "P4-0 6 通道 Watch 静止预检与软弹簧阶梯 AI 标定\n"
        << "协议 " << protocol << "，核 2，Z 轴 1，AI1，Watch 周期 50 us。\n"
        << "现场接触基准 " << contactPulse << " pulse。\n"
        << "Watch: PRF_LOOP(1201), ENC_POS(30000), ATL_TORQUE(61201), "
           "PRF_POS(6000), PRF_VEL(6001), AI(33000)\n"
        << "预检静止 2 s；阶梯每档停稳后等待 1.5 s、采录 2.5 s、再观察 1.0 s，"
           "另计批读和写盘，约 5.0～5.5 s/档。普通 ADC 请求 10 ms。\n"
        << "转场与阶梯均为 TRAP，1.0 mm/s，20.0 mm/s²。档间移动约 11.5 s，"
           "七档合计约 47～51 s，另计初始转场和连接。返回 " << zeroPulse << " pulse。\n"
        << "保护: 0～25000 pulse，跟随误差小于 500 pulse 或控制器更严上限，"
           "监控请求 5 ms、最大间隔 50 ms，规划速度上限 1.05 mm/s。\n"
        << "|AI1| 必须低于 2.50 V（软弹簧）及 9.90 V（饱和），停车余量据实际平滑减速度计算。\n"
        << "档位  方向        目标 pulse  标称 g\n";
    for (const auto& step : softSpringSteps) {
        out << step.stepIndex << "     " << std::setw(10) << step.direction << "  "
            << step.targetPulse << "         " << step.nominalForceG << '\n';
    }
}

void selfTest() {
    const std::array<long, 7> targets{{14330, 15600, 17100, 18600, 20100, 17100, 14330}};
    for (std::size_t i = 0; i < targets.size(); ++i) {
        const auto& step = softSpringSteps[i];
        require(step.stepIndex == static_cast<int>(i + 1) && step.targetPulse == targets[i] &&
                step.targetPulse >= siteLower && step.targetPulse <= siteUpper &&
                std::string(step.direction) == (i == 0 ? "start" : (i < 5 ? "ascending" : "descending")),
                "Point table test failed");
    }
    const auto rejects = [](auto action) {
        try { action(); } catch (const std::runtime_error&) { return; }
        throw std::runtime_error("Expected invalid data to be rejected");
    };
    const auto reserve = stoppingReserve(followLimitMax, 0.5);
    require(reserve == 561, "Unexpected stopping reserve");
    checkEnvelope(zeroPulse, reserve);
    rejects([&] { checkEnvelope(25001, reserve); });
    rejects([&] { checkEnvelope(24999, reserve); });
    rejects([&] { checkEnvelope(100, reserve); });
    rejects([] { stoppingReserve(followLimitMax, 0); });

    Columns columns{{{-2, 4294967295.0, 0, 1}, {10, 10, 10, 10}, {-1, 0, 1, -2},
                     {10, 10, 10, 10}, {0, 0, 0, 0}, {-5, 0, 7, 12}}};
    require(countDiscontinuities(columns, 4294967293u, 3) == 0, "Wraparound test failed");
    columns[0].back() = 3;
    require(countDiscontinuities(columns, 4294967293u, 3) == 1, "Gap detection failed");
    rejects([&] { countDiscontinuities(columns, 4294967293u, 2); });
    columns.back().pop_back();
    rejects([&] { countDiscontinuities(columns, 4294967293u, 3); });

    const std::vector<double> values{0, 24, 60, 96, 132, 61, -1.25};
    for (const auto* line : {"0 24 60 96 132 61 -1.25", "0,24,60,96,132,61,-1.25",
                             "0，24，60，96，132，61，-1.25", " 0 \t24 60, 96  132 61 -1.25 "}) {
        require(parseMeterReadings(line, values.size()) == values, "Meter parser test failed");
    }
    for (const auto* line : {"0 24 60", "0 24 NaN 96 132 61 0", "0 24 x 96 132 61 0",
                             "0 24 60 96 132 61 2001", "0 24 60 96 132 61 -51", "0,,24 60 96 132 61 0",
                             "0 24 60 96 132 61 0,"}) {
        rejects([&] { parseMeterReadings(line, values.size()); });
    }
    State returned{};
    returned.x = returned.planX = softSpringSteps.back().targetPulse;
    require(atTail(returned, zeroPulse) && !atTail(returned, peakPulse) &&
            validVoltage(0, -2.49, softSpringSafetyAdcV) && !validVoltage(0, 2.5, softSpringSafetyAdcV) &&
            !validVoltage(0, -2.5, softSpringSafetyAdcV) && !validVoltage(-1, 0, softSpringSafetyAdcV) &&
            !validVoltage(0, 9.90, adcSaturationV), "Return position or voltage guard test failed");
    std::cout << "P4-0 offline self-test passed: point table, stopping reserve, Watch frames, "
                 "meter parsing, safe return and ADC guards. No SDK calls.\n";
}

struct Stats {
    double median, sd, low, high;
};

Stats stats(std::vector<double> values) {
    require(!values.empty(), "No samples for statistics");
    double mean = 0, sum = 0;
    std::size_t count = 0;
    for (const auto value : values) {
        const double delta = value - mean;
        mean += delta / static_cast<double>(++count);
        sum += delta * (value - mean);
    }
    std::sort(values.begin(), values.end());
    return {(values[(count - 1) / 2] + values[count / 2]) / 2,
            std::sqrt(std::max(0.0, sum / static_cast<double>(count))), values.front(), values.back()};
}

struct Voltage {
    long long beginUs = 0, endUs = 0;
    double volts = std::numeric_limits<double>::quiet_NaN();
    unsigned long clock = 0;
    short rc = 0;
};

long long elapsedUs(Clock::time_point origin) {
    return std::chrono::duration_cast<std::chrono::microseconds>(Clock::now() - origin).count();
}

Voltage readVoltage(Clock::time_point origin) {
    Voltage value;
    value.beginUs = elapsedUs(origin);
    value.rc = GTN_GetAdc(core, adcChannel, &value.volts, 1, &value.clock);
    value.endUs = elapsedUs(origin);
    return value;
}

struct CaptureFiles {
    CaptureFiles(const fs::path& raw, const std::string& key)
        : watch(raw / (key + ".watch.csv")), adc(raw / (key + ".adc.csv")),
          batches(raw / (key + ".batches.csv")) {}
    fs::path watch, adc, batches;
};

struct StepSummary {
    std::size_t frames = 0;
    Stats ai{}, adcCount{}, adcV{}, current{}, encoder{};
};

void saveWatchRows(std::ostream& raw, const Columns& columns) {
    raw << watchHeader << '\n';
    std::size_t rows = 0;
    for (const auto& column : columns) rows = std::max(rows, column.size());
    for (std::size_t i = 0; i < rows; ++i) {
        raw << i;
        for (const auto& column : columns) {
            raw << ',';
            if (i < column.size()) raw << column[i];
        }
        raw << '\n';
    }
    raw.flush();
}

using StationaryCheck = std::function<Voltage()>;

StepSummary captureWatch(Recorder& card, std::ostream& log, const CaptureFiles& paths,
                         const std::string& prefix, Clock::time_point origin,
                         std::chrono::milliseconds duration, const StationaryCheck& stationary = {},
                         const std::function<void()>& abort = {}) {
    auto adc = createFile(paths.adc);
    auto raw = createFile(paths.watch);
    auto batches = createFile(paths.batches);
    adc << adcHeader << '\n';
    batches << batchHeader << '\n';
    std::vector<double> volts, counts;
    std::size_t samples = 0;
    bool mayBeRunning = false;
    CardClock before{};

    const auto freezeAndRead = [&](bool accept) -> Columns {
        card.stop();
        mayBeRunning = false;
        CardClock after{};
        TWatchInfo stopped{};
        std::exception_ptr snapshotFailure;
        try {
            after = readClock(card, log, prefix + "watch_after");
            stopped = card.info(prefix + "stopped");
        } catch (...) {
            snapshotFailure = std::current_exception();
        }
        auto data = readColumns(log, batches, origin, watchReadCapacity, watchChannels);
        saveWatchRows(raw, data.columns);
        raw.close();
        batches.close();
        const auto count = data.columns.front().size();
        log << prefix << "watch_frames=" << count << '\n';
        if (!accept) return std::move(data.columns);
        if (snapshotFailure) std::rethrow_exception(snapshotFailure);
        const auto afterRead = card.info(prefix + "after_read");
        require(data.aligned && !stopped.run && !afterRead.run && stopped.varCount == watchChannels.size() &&
                afterRead.varCount == stopped.varCount && afterRead.time == stopped.time &&
                afterRead.head == stopped.head && stopped.time == count,
                "Watch incomplete, truncated or changed during batch read");
        const auto gaps = countDiscontinuities(data.columns, before.tick, after.tick);
        const auto spanNs = static_cast<Ns>(count - 1) * corePeriod;
        log << prefix << "watch_discontinuities=" << gaps << '\n'
            << prefix << "watch_span_ns=" << spanNs << '\n'
            << prefix << "watch_clock_bracket_ok=1\n" << std::flush;
        require(gaps == 0, "Watch tick discontinuity");
        const auto requestedNs = std::chrono::duration_cast<std::chrono::nanoseconds>(duration).count();
        require(spanNs >= requestedNs - 2 * corePeriod, "Watch capture was shorter than the requested window");
        return std::move(data.columns);
    };

    Columns columns;
    try {
        require(!stopRequested(), "Operator stop");
        if (stationary) stationary();
        card.configure(watchChannels);
        before = readClock(card, log, prefix + "watch_before");
        require(!stopRequested(), "Operator stop");
        if (stationary) stationary();
        mayBeRunning = true;
        card.start();
        const auto deadline = Clock::now() + duration;
        const auto started = card.info(prefix + "started");
        require(started.run && started.varCount == watchChannels.size() &&
                started.interval == interval && started.mode == WATCH_MODE_STATIC,
                "Watch did not start with the expected configuration");

        Clock::time_point nextAdc{};
        while (Clock::now() < deadline) {
            const auto now = Clock::now();
            require(!stopRequested(), "Operator stop");
            const bool poll = now >= nextAdc;
            const auto voltage = stationary ? stationary() : readVoltage(origin);
            if (poll) {
                short count = 0;
                unsigned long stamp = 0;
                const auto begin = elapsedUs(origin);
                const short rc = GTN_GetAdcValue(core, adcChannel, &count, 1, &stamp);
                const auto end = elapsedUs(origin);
                adc << samples++ << ',' << voltage.beginUs << ',' << voltage.endUs
                    << ',' << begin << ',' << end << ',';
                if (voltage.rc == 0 && std::isfinite(voltage.volts)) adc << voltage.volts;
                adc << ',';
                if (rc == 0) adc << count;
                adc << ',';
                if (voltage.rc == 0) adc << voltage.clock;
                adc << ',';
                if (rc == 0) adc << stamp;
                adc << ',' << voltage.rc << ',' << rc << '\n';
                require(validVoltage(voltage.rc, voltage.volts,
                                     stationary ? softSpringSafetyAdcV : adcSaturationV) && rc == 0,
                        "ADC read failed or voltage reached its limit");
                volts.push_back(voltage.volts);
                counts.push_back(count);
                nextAdc = now + adcPollPeriod;
            }
            std::this_thread::sleep_until(std::min(deadline, now + (stationary ? sampleWait : adcPollPeriod)));
        }
        require(!stopRequested(), "Operator stop");
        columns = freezeAndRead(true);
        adc.close();
        log << prefix << "adc_samples=" << samples << '\n';
    } catch (...) {
        if (abort) abort();
        if (mayBeRunning) {
            try {
                freezeAndRead(false);
            } catch (const std::exception& error) {
                log << prefix << "partial_watch_error=" << error.what() << '\n';
            }
        }
        throw;
    }
    return {columns.front().size(), stats(std::move(columns[5])), stats(std::move(counts)),
            stats(std::move(volts)), stats(std::move(columns[2])), stats(std::move(columns[1]))};
}

std::string sha256(const fs::path& path) {
    std::ifstream input(path, std::ios::binary | std::ios::ate);
    require(bool(input), "Cannot open file for SHA-256");
    const auto size = input.tellg();
    require(size >= 0 && static_cast<std::uint64_t>(size) <= std::numeric_limits<ULONG>::max(),
            "File size is not supported for SHA-256");
    std::vector<UCHAR> bytes(static_cast<std::size_t>(size));
    input.seekg(0);
    if (!bytes.empty()) input.read(reinterpret_cast<char*>(bytes.data()), static_cast<std::streamsize>(size));
    require(bool(input), "Cannot read file for SHA-256");
    BCRYPT_ALG_HANDLE algorithm = nullptr;
    require(BCryptOpenAlgorithmProvider(&algorithm, BCRYPT_SHA256_ALGORITHM, nullptr, 0) == 0,
            "Cannot initialize SHA-256");
    std::array<UCHAR, 32> digest{};
    const auto status = BCryptHash(algorithm, nullptr, 0, bytes.data(), static_cast<ULONG>(bytes.size()),
                                   digest.data(), static_cast<ULONG>(digest.size()));
    BCryptCloseAlgorithmProvider(algorithm, 0);
    require(status == 0, "Cannot calculate SHA-256");
    std::ostringstream hex;
    hex << std::hex << std::setfill('0');
    for (const auto value : digest) hex << std::setw(2) << static_cast<unsigned int>(value);
    return hex.str();
}

void logHash(std::ostream& log, const fs::path& path) {
    const auto digest = sha256(path);
    log << "sha256." << path.filename().string() << '=' << digest << '\n';
}

void logCaptureHashes(std::ostream& log, const CaptureFiles& files) {
    for (const auto& path : {files.watch, files.adc, files.batches}) {
        if (fs::exists(path)) logHash(log, path);
    }
}

void checkWatchIdle(Recorder& card) {
    const auto timer = card.info("preflight_timer");
    const auto background = card.info("preflight_background", WATCH_GROUP_BACKGROUND);
    require(!timer.enable && !timer.run && !background.enable && !background.run,
            "Timer or Background Watch group is active");
}

Ns checkAcquisition(Recorder& card, std::ostream& log) {
    const auto period = verifyCorePeriod(card, log);
    require(period == corePeriod, "Core period is not 50000 ns");
    double filter = 0;
    card.check("GTN_GetAdcFilterPrm", GTN_GetAdcFilterPrm(core, adcChannel, &filter));
    require(std::isfinite(filter), "Invalid AI1 filter coefficient");
    log << "adc_filter_coefficient=" << filter << '\n';
    return period;
}

void startManifest(std::ostream& log, const std::string& id, const char* mode, const char* confirmation) {
    log << "session_id=" << id << "\nprotocol=" << protocol << "\nmode=" << mode
        << "\ncontact_pulse=" << contactPulse << "\nconfirmation=" << confirmation << "\nbuild=" << __DATE__ << ' ' << __TIME__
        << "\nconnection=PCIe_5\ncore=" << core << "\naxis=" << axis << "\nadc_channel=" << adcChannel
        << "\nhost_timebase=steady_clock_us_from_session_origin\ncard_watch_timebase=interrupt_tick_u32"
        << "\ncurrent_unit=raw\nwatch_read_capacity=" << watchReadCapacity
        << "\nadc_poll_requested_ms=" << adcPollPeriod.count() << "\nadc_saturation_v=" << adcSaturationV
        << "\nwatch_interval=" << interval << '\n' << std::flush;
}

double axisReference(Recorder& card, std::ostream& log, const char* label) {
    double pos = 0, vel = 0, planPos = 0, planVel = 0;
    short current = 0;
    unsigned long posClock = 0, velClock = 0, planPosClock = 0, planVelClock = 0;
    const std::string key(label);
    card.check(key + ".GTN_GetEncPos", GTN_GetEncPos(core, axis, &pos, 1, &posClock));
    card.check(key + ".GTN_GetEncVel", GTN_GetEncVel(core, axis, &vel, 1, &velClock));
    card.check(key + ".GTN_GetAtlTorque", GTN_GetAtlTorque(core, axis, &current));
    card.check(key + ".GTN_GetPrfPos", GTN_GetPrfPos(core, axis, &planPos, 1, &planPosClock));
    card.check(key + ".GTN_GetPrfVel", GTN_GetPrfVel(core, axis, &planVel, 1, &planVelClock));
    log << key << ".encoder_pulse=" << pos << '\n' << key << ".encoder_clock=" << posClock << '\n'
        << key << ".encoder_velocity=" << vel << '\n' << key << ".encoder_velocity_clock=" << velClock << '\n'
        << key << ".current_raw=" << current << '\n' << key << ".plan_pulse=" << planPos << '\n'
        << key << ".plan_clock=" << planPosClock << '\n' << key << ".plan_velocity=" << planVel << '\n'
        << key << ".plan_velocity_clock=" << planVelClock << '\n';
    require(std::isfinite(pos) && std::isfinite(planPos) && std::abs(vel) <= velocityTol &&
            std::abs(planVel) <= velocityTol, "Axis is not stationary");
    return pos;
}

void printSummary(const StepSummary& summary) {
    std::cout << "帧数=" << summary.frames << " | Watch AI中位数=" << summary.ai.median
              << "，SD=" << summary.ai.sd << " SDK | ADC=" << summary.adcV.median << " V ("
              << summary.adcCount.median << " count) | 电流=" << summary.current.median
              << " raw | 编码器跨度=" << summary.encoder.high - summary.encoder.low << " pulse\n";
}

int runWatch6Probe(const char* confirmation) {
    const auto root = projectRoot(L"ZRForceAcquisition.vcxproj");
    const auto id = sessionId("Z-P4-0-W6_");
    const CaptureFiles files(root / L"data/raw", id);
    auto log = createFile(root / L"manifest" / (id + ".txt"));
    startManifest(log, id, "probe", confirmation);
    log << "watch_duration_ms=" << probeDuration.count() << '\n';
    const auto origin = Clock::now();
    Recorder card(log);
    StepSummary summary;
    bool complete = false;
    try {
        require(!stopRequested(), "Operator stop");
        card.connect();
        checkAcquisition(card, log);
        const auto before = axisReference(card, log, "axis_before");
        summary = captureWatch(card, log, files, "", origin, probeDuration);
        const auto after = axisReference(card, log, "axis_after");
        require(std::max({before, after, summary.encoder.high}) -
                std::min({before, after, summary.encoder.low}) <= positionMargin,
                "Probe encoder span exceeds 10 pulse");
        complete = true;
    } catch (const std::exception& error) {
        log << "error=" << error.what() << '\n';
        std::cerr << error.what() << '\n';
    }
    card.cleanup();
    logCaptureHashes(log, files);
    complete = complete && card.cleanupOk;
    log << "outcome=" << (complete ? "complete" : "incomplete") << '\n' << std::flush;
    std::cout << "会话 " << id << ' ' << (complete ? "结构验收通过。 " : "采录未通过。 ");
    if (summary.frames) printSummary(summary);
    else std::cout << '\n';
    return complete ? 0 : 1;
}

double configureFollowLimit(Recorder& card, Axis& motor, std::ostream& log) {
    motor.setFollowLimit(followLimitMax);
    // Axis keeps its checked limit private. Read the configured limit for the
    // strict monitor comparison and for the stopping-reserve calculation.
    long configured = 0;
    card.check("monitor.GTN_GetAxisPosErrLimit", GTN_GetAxisPosErrLimit(core, axis, &configured));
    require(configured >= 0, "Invalid configured following-error limit");
    const auto effective = configured > 0 ? std::min(double(configured), followLimitMax) : followLimitMax;
    log << "monitor_follow_limit_pulse=" << effective << '\n';
    return effective;
}

void checkFollowing(const State& state, double followLimit) {
    require(std::abs(state.error) < followLimit && std::abs(state.x - state.planX) < followLimit,
            "Following error reached the effective limit");
}

void checkInitial(Recorder& card, std::ostream& log, const State& state, double followLimit) {
    log << "initial.encoder_pulse=" << state.x << "\ninitial.planner_pulse=" << state.planX
        << "\ninitial.encoder_velocity=" << state.v << "\ninitial.planner_velocity=" << state.planV
        << "\ninitial.mode=" << state.mode << "\ninitial.planner=" << state.planner
        << "\ninitial.status=" << state.status << "\ninitial.enabled=" << bool(state.status & enableMask)
        << "\ninitial.fault_bits=" << (state.status & faultMask) << "\ninitial.limit_plus=" << state.plus
        << "\ninitial.limit_minus=" << state.minus << "\ninitial.following_error_pulse=" << state.error << '\n';
    require(state.idle() && std::abs(state.planV) <= velocityTol, "Axis is not stationary");
    checkFollowing(state, followLimit);
    double smooth = 0, abrupt = 0;
    card.check("GTN_GetStopDec", GTN_GetStopDec(core, axis, &smooth, &abrupt));
    require(std::isfinite(abrupt) && abrupt > 0, "Invalid abrupt stop deceleration");
    const auto reserve = stoppingReserve(followLimit, smooth);
    log << "smooth_stop_dec_pulse_ms2=" << smooth << "\nabrupt_stop_dec_pulse_ms2=" << abrupt
        << "\nstop_reserve_pulse=" << reserve
        << "\npath_with_reserve_lower=" << std::min(state.x, double(zeroPulse)) - reserve
        << "\npath_with_reserve_upper=" << std::max(state.x, double(peakPulse)) + reserve << '\n';
    checkEnvelope(state.x, reserve);
    checkWatchIdle(card);
}

int runPreflight() {
    const auto root = projectRoot(L"ZRForceAcquisition.vcxproj");
    const auto id = sessionId("Z-P4-0-AI-RO_");
    auto log = createFile(root / L"manifest" / (id + ".txt"));
    startManifest(log, id, "preflight", "read_only");
    Recorder card(log);
    Axis motor(card, log);
    bool complete = false;
    try {
        require(!stopRequested(), "Operator stop");
        card.connect();
        checkAcquisition(card, log);
        const auto followLimit = configureFollowLimit(card, motor, log);
        const auto state = motor.feedback();
        checkInitial(card, log, state, followLimit);
        motor.validate(state);
        const auto voltage = readVoltage(Clock::now());
        log << "initial.adc_v=" << voltage.volts << "\ninitial.adc_clock_raw=" << voltage.clock
            << "\ninitial.adc_rc=" << voltage.rc << '\n';
        require(validVoltage(voltage.rc, voltage.volts, softSpringSafetyAdcV), "AI1 read or voltage guard failed");
        complete = true;
    } catch (const std::exception& error) {
        log << "error=" << error.what() << '\n';
        std::cerr << error.what() << '\n';
    }
    card.cleanup();
    complete = complete && card.cleanupOk;
    log << "outcome=" << (complete ? "complete" : "incomplete") << '\n' << std::flush;
    std::cout << "只读预检 " << id << (complete ? " 通过。\n" : " 未通过。\n");
    return complete ? 0 : 1;
}

using StepSummaries = std::array<StepSummary, softSpringSteps.size()>;

void writeMeter(const fs::path& destination, const StepSummaries& summaries,
                const std::vector<double>& readings) {
    auto pending = destination;
    pending += L".pending";
    try {
        auto csv = createFile(pending);
        csv << "step_index,direction,target_pulse,nominal_force_g,watch_frames,watch_ai_median_sdk,"
               "watch_ai_sd_sdk,adc_count_median,adc_v_median,current_median_raw,enc_pos_min_pulse,"
               "enc_pos_max_pulse,meter_g\n";
        for (std::size_t i = 0; i < softSpringSteps.size(); ++i) {
            const auto& step = softSpringSteps[i];
            const auto& summary = summaries[i];
            csv << step.stepIndex << ',' << step.direction << ',' << step.targetPulse << ','
                << step.nominalForceG << ',' << summary.frames << ',' << summary.ai.median << ','
                << summary.ai.sd << ',' << summary.adcCount.median << ',' << summary.adcV.median << ','
                << summary.current.median << ',' << summary.encoder.low << ',' << summary.encoder.high << ',';
            if (!readings.empty()) csv << readings[i];
            csv << '\n';
        }
        csv.close();
        require(MoveFileExW(pending.c_str(), destination.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH),
                "Cannot publish meter_readings.csv");
    } catch (...) {
        std::error_code ignored;
        fs::remove(pending, ignored);
        throw;
    }
}

bool readLine(std::string& line) {
    DWORD mode = 0;
    const auto console = GetStdHandle(STD_INPUT_HANDLE);
    if (!GetConsoleMode(console, &mode)) return bool(std::getline(std::cin, line));
    std::wstring input;
    std::array<wchar_t, 256> chunk{};
    DWORD count = 0;
    do {
        if (!ReadConsoleW(console, chunk.data(), static_cast<DWORD>(chunk.size()), &count, nullptr) || !count) {
            return false;
        }
        input.append(chunk.data(), count);
    } while (input.back() != L'\n');
    while (!input.empty() && (input.back() == L'\r' || input.back() == L'\n')) input.pop_back();
    const auto length = static_cast<int>(input.size());
    const auto bytes = WideCharToMultiByte(CP_UTF8, 0, input.data(), length, nullptr, 0, nullptr, nullptr);
    line.resize(static_cast<std::size_t>(bytes));
    return !length || (bytes > 0 && WideCharToMultiByte(CP_UTF8, 0, input.data(), length, line.data(),
                                                       bytes, nullptr, nullptr) == bytes);
}

std::vector<double> promptMeter(const StepSummaries& summaries) {
    std::cout << "全部 7 档采录已完成，轴已安全停稳于 " << zeroPulse << " pulse 且控制卡已断开。\n"
                 "档位 | 方向 | 目标(pulse) | Watch AI(SDK) | ADC(V) | ADC(count) | 电流(raw)\n";
    for (std::size_t i = 0; i < softSpringSteps.size(); ++i) {
        const auto& step = softSpringSteps[i];
        const auto& summary = summaries[i];
        std::cout << step.stepIndex << " | " << step.direction << " | " << step.targetPulse << " | "
                  << summary.ai.median << " | " << summary.adcV.median << " | " << summary.adcCount.median
                  << " | " << summary.current.median << '\n';
    }
    std::string line;
    while (!cancelled.load()) {
        std::cout << "请按 1～7 档顺序一次性输入仪表读数（g，空格或逗号分隔），S 跳过稍后离线填写 > " << std::flush;
        if (!readLine(line) || line == "S" || line == "s" || cancelled.load()) return {};
        std::vector<double> readings;
        try {
            readings = parseMeterReadings(line, softSpringSteps.size());
        } catch (const std::exception& error) {
            std::cout << error.what() << '\n';
            continue;
        }
        std::cout << "档位 | 方向 | pulse | 仪表(g) | Watch AI(SDK) | ADC(V)\n";
        for (std::size_t i = 0; i < readings.size(); ++i) {
            const auto& step = softSpringSteps[i];
            std::cout << step.stepIndex << " | " << step.direction << " | " << step.targetPulse << " | "
                      << readings[i] << " | " << summaries[i].ai.median << " | " << summaries[i].adcV.median << '\n';
        }
        while (true) {
            std::cout << "确认写入以上 7 个读数？[Y 确认 / N 重输 / S 跳过] > " << std::flush;
            if (!readLine(line) || cancelled.load() || line == "S" || line == "s") return {};
            if (line == "Y" || line == "y") return readings;
            if (line == "N" || line == "n") break;
        }
    }
    return {};
}

int runStaircase(bool authorized) {
    const auto root = projectRoot(L"ZRForceAcquisition.vcxproj");
    const auto raw = root / L"data/raw";
    const auto id = sessionId("Z-P4-0-AI_");
    const auto meter = raw / (id + ".meter_readings.csv");
    const auto monitorPath = raw / (id + ".monitor.csv");
    auto log = createFile(root / L"manifest" / (id + ".txt"));
    startManifest(log, id, "staircase", authorized ? "authorized" : "confirmed_y");
    log << "site_lower_pulse=" << siteLower << "\nsite_upper_pulse=" << siteUpper
        << "\nstep_speed_mm_s=" << stepSpeed << "\nstep_acceleration_mm_s2=" << stepAcceleration
        << "\ntransfer_speed_mm_s=" << transferSpeed << "\ntransfer_acceleration_mm_s2=" << transferAcceleration
        << "\nsoft_spring_safety_v=" << softSpringSafetyAdcV << "\nmonitor_max_gap_ms=" << monitorGap.count()
        << "\nmonitor_requested_ms=" << sampleWait.count() << "\nsettle_wait_ms=" << settleWait.count()
        << "\nwatch_duration_ms=" << watchCaptureDuration.count() << "\npost_capture_hold_ms="
        << postCaptureHold.count() << "\nreturn_target_pulse=" << zeroPulse << '\n';
    auto monitor = createFile(monitorPath);
    monitor << "phase,host_us,encoder_pulse,encoder_velocity,planner_pulse,planner_velocity,status,mode,"
               "planner_mode,limit_plus,limit_minus,following_error_pulse,adc_begin_us,adc_end_us,"
               "adc_clock_raw,adc_v,adc_rc\n";

    const auto origin = Clock::now();
    Recorder card(log);
    Clock::time_point previousMonitor{};
    double minimum = siteLower, maximum = siteUpper, followLimit = followLimitMax;
    double activeSpeedCap = transferSpeed;
    std::string phase = "initial";
    Voltage voltage;
    Axis motor(card, log, [&](const State& state) {
        require(!stopRequested(), "Operator stop");
        const auto now = Clock::now();
        require(previousMonitor == Clock::time_point{} || now - previousMonitor <= monitorGap,
                "Monitor gap exceeded 50 ms");
        previousMonitor = now;
        require(state.x >= minimum && state.x <= maximum && std::abs(state.planV) <= activeSpeedCap + 0.05,
                "Position or planner velocity outside monitor envelope");
        checkFollowing(state, followLimit);
        voltage = readVoltage(origin);
        monitor << phase << ',' << elapsedUs(origin) << ',' << state.x << ',' << state.v << ',' << state.planX
                << ',' << state.planV << ',' << state.status << ',' << state.mode << ',' << state.planner
                << ',' << state.plus << ',' << state.minus << ',' << state.error << ',' << voltage.beginUs
                << ',' << voltage.endUs << ',' << voltage.clock << ',' << voltage.volts << ',' << voltage.rc << '\n';
        require(validVoltage(voltage.rc, voltage.volts, softSpringSafetyAdcV), "AI1 read or voltage guard failed");
    });

    StepSummaries summaries{};
    std::vector<CaptureFiles> files;
    bool complete = false;
    try {
        require(!stopRequested(), "Operator stop");
        card.connect();
        const auto period = checkAcquisition(card, log);
        followLimit = configureFollowLimit(card, motor, log);
        const auto initial = motor.read();
        checkInitial(card, log, initial, followLimit);
        minimum = std::min(initial.x, double(zeroPulse)) - positionMargin;
        maximum = std::max(initial.x, double(peakPulse)) + positionMargin;

        const auto move = [&](long from, long target, double speed, double acc) {
            activeSpeedCap = speed;
            motor.readyAt(from, nullptr, "");
            motor.setTrap(target, speed, acc, log, phase.c_str(), period);
            motor.readyAt(from, nullptr, "");
            motor.issue();
            motor.settle(from, target, std::abs(mm(target - from)) / speed + 4.0, nullptr, "");
        };
        previousMonitor = {};  // Begin the transfer monitor after static preflight.
        phase = "initial_transfer";
        if (!initial.at(zeroPulse) || !atTail(initial, zeroPulse)) {
            move(pulse(mm(initial.x)), zeroPulse, transferSpeed, transferAcceleration);
        }
        minimum = zeroPulse - positionMargin;
        maximum = peakPulse + positionMargin;
        activeSpeedCap = stepSpeed;
        std::cout << "会话 " << id << '\n';

        long previousTarget = zeroPulse;
        for (const auto& step : softSpringSteps) {
            const std::string key = "step0" + std::to_string(step.stepIndex);
            phase = key + "_move";
            if (step.stepIndex > 1) move(previousTarget, step.targetPulse, stepSpeed, stepAcceleration);
            previousTarget = step.targetPulse;
            const auto direction = step.stepIndex == 1 ? "起点" : (step.stepIndex <= 5 ? "上行" : "下行");
            std::cout << ">>> [档位 " << step.stepIndex << "/7 · " << direction << "] 已停稳于 "
                      << step.targetPulse << " pulse。请观察并记下仪表稳定读数（约 5.5 s）。\n" << std::flush;
            log << key << ".trial_id=" << id << '_' << key << "\n" << key << ".attempt=1\n"
                << key << ".target_pulse=" << step.targetPulse << "\n" << key << ".direction="
                << step.direction << "\n" << key << ".nominal_force_g=" << step.nominalForceG << '\n';

            TailWindow tail;
            const auto stationary = [&] {
                const auto state = motor.read();
                require(atTail(state, step.targetPulse), "Hold left its stationary target");
                const auto tracking = tail.open;
                const auto started = tail.startUs;
                tail.extend(Axis::hostUs(Clock::now()), state.x);
                require(!tracking || started == tail.startUs, "Position drift or gap during stationary hold");
                return voltage;
            };
            const auto hold = [&](std::chrono::milliseconds duration) {
                const auto until = Clock::now() + duration;
                do {
                    stationary();
                    std::this_thread::sleep_until(std::min(until, Clock::now() + sampleWait));
                } while (Clock::now() < until);
            };

            phase = key + "_settle";
            hold(settleWait);
            phase = key + "_watch";
            files.emplace_back(raw, id + '_' + key);
            auto& summary = summaries[static_cast<std::size_t>(step.stepIndex - 1)];
            summary = captureWatch(card, log, files.back(), key + ".", origin, watchCaptureDuration, stationary,
                                   [&] { motor.abort(log); });
            previousMonitor = {};  // Controller is stationary during synchronous Watch read and disk I/O.
            tail = {};
            phase = key + "_post_capture";
            stationary();
            require(summary.encoder.high - summary.encoder.low <= positionMargin, "Watch encoder span exceeds 10 pulse");
            std::cout << "档位 " << step.stepIndex << "/7 采录完成 ";
            printSummary(summary);
            hold(postCaptureHold);
        }

        phase = "returned";
        require(atTail(motor.read(), zeroPulse), "Final unloaded position was not confirmed");
        monitor.close();
        writeMeter(meter, summaries, {});
        complete = true;
    } catch (const std::exception& error) {
        motor.abort(log);
        log << "error=" << error.what() << '\n';
        std::cerr << error.what() << '\n';
    }

    card.cleanup();
    if (monitor.is_open()) monitor.close();
    for (const auto& capture : files) logCaptureHashes(log, capture);
    logHash(log, monitorPath);
    if (fs::exists(meter)) logHash(log, meter);
    complete = complete && card.cleanupOk;
    log << "outcome=" << (complete ? "complete" : "incomplete") << '\n';
    if (!complete) {
        log << std::flush;
        std::cout << "阶梯采录未完成或控制卡关闭失败，已保存可用数据。会话 " << id << '\n';
        return 1;
    }
    log << "meter_readings_status=pending_offline_entry\n" << std::flush;
    const auto readings = authorized ? std::vector<double>{} : promptMeter(summaries);
    if (!readings.empty()) {
        writeMeter(meter, summaries, readings);
        logHash(log, meter);
        log << "meter_readings_status=recorded\n" << std::flush;
        std::cout << "已保存 7 档仪表读数。会话 " << id << '\n';
    } else {
        std::cout << "原始数据已保存，仪表读数待离线录入。会话 " << id << '\n';
    }
    return 0;
}

bool confirmStart() {
    std::cout << "确认 Z 已就绪、R 已固定，限位、急停与抱闸条件适用。"
                 "Watch 采录会覆盖空闲 Timer 组原有记录。\n"
                 "核对现场安全条件后输入 Y 开始，其他任意输入退出 > " << std::flush;
    std::string input;
    return readLine(input) && (input == "Y" || input == "y");
}
}  // namespace

int main(int argc, char** argv) {
    const bool interactive = argc == 1;
    const auto pauseIfInteractive = [interactive] {
        if (!interactive || cancelled.load()) return;
        std::cout << "按回车键关闭窗口..." << std::flush;
        std::string ignored;
        readLine(ignored);
    };
    try {
        SetConsoleOutputCP(CP_UTF8);
        SetConsoleCP(CP_UTF8);
        const std::string action = argc > 1 ? argv[1] : "";
        if (argc == 2 && action == "--plan") {
            printPlan(std::cout);
            return 0;
        }
        if (argc == 2 && action == "--self-test") {
            selfTest();
            return 0;
        }
        const bool authorized = argc == 3 && action == "--run-staircase" && std::string(argv[2]) == "--authorized";
        require(argc == 1 || authorized || (argc == 2 && (action == "--preflight" ||
                action == "--probe-watch6" || action == "--run-staircase")), "Unknown argument");
        require(SetConsoleCtrlHandler(onCtrl, TRUE), "Cannot install console cancellation handler");
        if (action == "--preflight") return runPreflight();

        printPlan(std::cout);
        if (action == "--probe-watch6") return runWatch6Probe("command_line");
        std::string mode;
        if (interactive) {
            std::cout << "请选择模式：1 6通道Watch静止预检(2s，不动轴) | "
                         "2 软弹簧多点阶梯AI标定(7档自动运行，结束后统一录入仪表读数) | Q 退出 > " << std::flush;
            if (!readLine(mode) || (mode != "1" && mode != "2")) return 0;
        } else {
            mode = "2";
        }
        if (!authorized && !confirmStart()) return 0;
        const int code = mode == "1" ? runWatch6Probe("confirmed_y") : runStaircase(authorized);
        pauseIfInteractive();
        return code;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        pauseIfInteractive();
        return 1;
    }
}
