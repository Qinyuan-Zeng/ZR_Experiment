#include "matched_motion.hpp"
#include <bcrypt.h>

#pragma comment(lib, "bcrypt.lib")
#pragma comment(lib, "delayimp.lib")

namespace {
using namespace matched_motion;

constexpr char protocol[] = "Z-P4-0-TIMING-01";
constexpr short adcChannel = 1;
constexpr Ns corePeriod = 50000;
constexpr long siteLower = 0, siteUpper = 25000;
constexpr long unloadedPulse = 14330, preloadLowPulse = 16000, preloadHighPulse = 20000;
constexpr double transferSpeed = 2.0, transferAcc = 20.0, maxCycleSpeed = 10.0, cycleAcc = 400.0;
constexpr double followLimitMax = 500.0, positionMargin = 50.0, speedMargin = 0.15;
constexpr double adcSaturationV = 9.90, softSpringSafetyAdcV = 2.50;
constexpr auto monitorGap = 50ms, sampleWait = 5ms;
constexpr auto preHold = 500ms, topHold = 1000ms, bottomHold = 1000ms;
constexpr unsigned long watchReadCapacity = 200000UL;

const std::array<TWatchVar, 6> watchChannels{{
    {WATCH_VAR_PRF_LOOP, 1, 1}, {WATCH_VAR_ENC_POS, axis, 1}, {WATCH_VAR_ATL_TORQUE, axis, 1},
    {WATCH_VAR_PRF_POS, axis, 1}, {WATCH_VAR_PRF_VEL, axis, 1}, {WATCH_VAR_AI, adcChannel, 1},
}};
constexpr char watchHeader[] = "frame,card_tick_sdk,encoder_position_raw,current_feedback_raw,"
                              "planner_position_watch,planner_velocity_watch,ai_sdk";
using Columns = std::array<std::vector<double>, watchChannels.size()>;

struct CycleSpec {
    int cycleIndex;
    double speedMmS, accMmS2;
};

constexpr std::array<CycleSpec, 5> timingCycles{{
    {1, 10.0, cycleAcc}, {2, 10.0, cycleAcc}, {3, 10.0, cycleAcc},
    {4, 5.0, cycleAcc}, {5, 5.0, cycleAcc},
}};

double stoppingReserve(double followLimit, double smoothPulseMs2) {
    require(std::isfinite(smoothPulseMs2) && smoothPulseMs2 > 0, "Invalid smooth stop deceleration");
    const double velocityPulseMs = maxCycleSpeed * pulsePerMm / 1000;
    return followLimit + positionMargin + velocityPulseMs * monitorGap.count()
           + velocityPulseMs * velocityPulseMs / (2 * smoothPulseMs2);
}

void checkEnvelope(double x, double reserve) {
    require(std::isfinite(x) && std::isfinite(reserve) && reserve > 0 &&
            std::min(x, double(unloadedPulse)) - reserve >= siteLower &&
            std::max(x, double(preloadHighPulse)) + reserve <= siteUpper,
            "Insufficient full-path stopping reserve within 0..25000 pulse");
}

bool validVoltage(short rc, double volts, double limit = softSpringSafetyAdcV) {
    return rc == 0 && std::isfinite(volts) && std::abs(volts) < limit && std::abs(volts) < adcSaturationV;
}

bool validSpeed(double plannerPulseMs, double speedMmS) {
    return std::abs(plannerPulseMs) <= (speedMmS + speedMargin) * pulsePerMm / 1000;
}

void checkFollow(const State& state, double followLimit) {
    require(std::abs(state.error) < followLimit && std::abs(state.x - state.planX) < followLimit,
            "Following error reached the effective limit");
}

bool atEndpoint(const State& state, long target) {
    return state.atTailPosition(target) && std::abs(state.planV) <= velocityTol;
}

bool stableEndpoint(const std::array<State, 3>& samples, long target) {
    const auto bounds = std::minmax_element(samples.begin(), samples.end(),
                                            [](const State& a, const State& b) { return a.x < b.x; });
    return std::all_of(samples.begin(), samples.end(),
                       [target](const State& state) { return atEndpoint(state, target); }) &&
           bounds.second->x - bounds.first->x <= tailSpanPulse;
}

void confirmEndpoint(Axis& motor, long target) {
    // Encoder velocity is retained in the monitor CSV. A one-frame spike
    // at standstill does not override stable encoder and planner positions.
    std::array<State, 3> samples{};
    for (std::size_t i = 0; i < samples.size(); ++i) {
        if (i) std::this_thread::sleep_for(sampleWait);
        samples[i] = motor.read();
    }
    require(stableEndpoint(samples, target), "Position or planner did not confirm a stable endpoint");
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

void printPlan(std::ostream& out) {
    out << "P4-0 预压软弹簧动态对时 " << protocol << '\n'
        << "用编码器波形与 AI、电流同步对照，测量延时、低通和刷新周期。\n"
        << "核 2，Z 轴 1，AI1，Watch 周期 50 us，读盘容量 200000 帧/通道。\n"
        << "PRF_LOOP(1201), ENC_POS(30000), ATL_TORQUE(61201), "
           "PRF_POS(6000), PRF_VEL(6001), AI(33000)\n"
        << "先以 2.0 mm/s、20.0 mm/s² 转场到 16000 pulse，结束后同参数退回 14330 pulse。\n"
        << "每趟单次连续采录：pre_hold 500 ms → press → top_hold 1000 ms → release → bottom_hold 1000 ms。\n"
        << "全程预计约 25～30 s，初始转场耗时随起点变化。\n"
        << "正反行程 16000 ↔ 20000 pulse，采集包络 15950～20050 pulse，站点边界 0～25000 pulse。\n"
        << "停车余量按 10 mm/s 和实读平滑减速度核算；跟随误差小于 500 pulse 或控制器更严上限。\n"
        << "监控请求 5 ms、上限 50 ms，规划速度不超过请求值 + 0.15 mm/s，AI1 |V| < 2.50 V、< 9.90 V。\n"
        << "趟次 | 起点 | 上点 | 返回 | 速度(mm/s) | 加速度(mm/s²)\n";
    for (const auto& cycle : timingCycles) {
        out << cycle.cycleIndex << " | " << preloadLowPulse << " | " << preloadHighPulse << " | "
            << preloadLowPulse << " | " << cycle.speedMmS << " | " << cycle.accMmS2 << '\n';
    }
}

void selfTest() {
    for (std::size_t i = 0; i < timingCycles.size(); ++i) {
        const auto& cycle = timingCycles[i];
        require(cycle.cycleIndex == static_cast<int>(i + 1) && cycle.speedMmS == (i < 3 ? 10 : 5) &&
                cycle.accMmS2 == 400, "Cycle table failed");
    }
    require(unloadedPulse == 14330 && preloadLowPulse == 16000 && preloadHighPulse == 20000,
            "Position table failed");
    const auto rejects = [](auto action) {
        try { action(); } catch (const std::runtime_error&) { return; }
        throw std::runtime_error("Expected invalid data to be rejected");
    };
    const auto reserve = stoppingReserve(followLimitMax, 0.5);
    require(reserve == 1150 && stoppingReserve(300, 0.5) == 950, "10 mm/s stop reserve failed");
    checkEnvelope(unloadedPulse, reserve);
    checkEnvelope(23850, reserve);
    rejects([&] { checkEnvelope(23851, reserve); });
    rejects([&] { checkEnvelope(1149, reserve); });
    rejects([] { stoppingReserve(followLimitMax, 0); });

    Columns columns{{{-2, 4294967295.0, 0, 1}, {10, 10, 10, 10}, {-1, 0, 1, -2},
                     {10, 10, 10, 10}, {0, 0, 0, 0}, {-5, 0, 7, 12}}};
    require(countDiscontinuities(columns, 4294967293u, 3) == 0, "Watch tick wrap failed");
    columns[0].back() = 3;
    require(countDiscontinuities(columns, 4294967293u, 3) == 1, "Watch gap detection failed");
    rejects([&] { countDiscontinuities(columns, 4294967293u, 2); });
    columns[5].pop_back();
    rejects([&] { countDiscontinuities(columns, 4294967293u, 3); });
    require(validVoltage(0, -2.49) && !validVoltage(0, 2.50) && !validVoltage(0, -2.50) &&
            validVoltage(0, 9.89, 10) && !validVoltage(0, 9.90, 10) && !validVoltage(1, 0) &&
            !validVoltage(0, std::numeric_limits<double>::quiet_NaN()), "ADC guards failed");
    require(validSpeed(10.15, 10) && validSpeed(-5.15, 5) && validSpeed(2.15, 2) &&
            !validSpeed(-10.16, 10) && !validSpeed(5.16, 5) && !validSpeed(2.16, 2), "Speed guards failed");
    State parked{};
    parked.x = parked.planX = preloadLowPulse;
    auto spike = parked;
    spike.v = -20;
    require(stableEndpoint({{parked, spike, parked}}, preloadLowPulse), "Isolated encoder velocity spike rejected");
    auto drifting = parked;
    drifting.x += 8;
    require(!stableEndpoint({{parked, spike, drifting}}, preloadLowPulse), "Position drift accepted");
    auto moving = parked;
    moving.status = movingMask;
    require(!stableEndpoint({{parked, moving, parked}}, preloadLowPulse), "Moving state accepted");
    moving.status = 0;
    moving.planV = 0.1;
    require(!stableEndpoint({{parked, moving, parked}}, preloadLowPulse), "Unexpected planner motion accepted");
    moving.planV = 0;
    moving.planX += 11;
    require(!stableEndpoint({{parked, moving, parked}}, preloadLowPulse), "Wrong planner endpoint accepted");
    std::cout << "P4-0 timing offline self-test passed: cycle table, stop reserve, six Watch columns, "
                 "tick wrap/gaps, ADC/speed guards and three-sample endpoint checks. No SDK calls.\n";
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


long long elapsedUs(Clock::time_point origin) {
    return std::chrono::duration_cast<std::chrono::microseconds>(Clock::now() - origin).count();
}

struct Adc {
    double volts = std::numeric_limits<double>::quiet_NaN();
    unsigned long clock = 0;
    short rc = 0;
};

Adc readAdc() {
    Adc sample;
    sample.rc = GTN_GetAdc(core, adcChannel, &sample.volts, 1, &sample.clock);
    return sample;
}

double configureFollowLimit(Recorder& card, Axis& motor, std::ostream& log) {
    motor.setFollowLimit(followLimitMax);
    long configured = 0;
    card.check("monitor.GTN_GetAxisPosErrLimit", GTN_GetAxisPosErrLimit(core, axis, &configured));
    require(configured >= 0, "Invalid configured following-error limit");
    const auto effective = configured > 0 ? std::min(double(configured), followLimitMax) : followLimitMax;
    log << "monitor_follow_limit_pulse=" << effective << '\n';
    return effective;
}

void startManifest(std::ostream& log, const std::string& id, const char* mode, const char* confirmation) {
    log << "session_id=" << id << "\nprotocol=" << protocol << "\nmode=" << mode
        << "\nconfirmation=" << confirmation << "\nbuild=" << __DATE__ << ' ' << __TIME__
        << "\nconnection=PCIe_5\ncore=" << core << "\naxis=" << axis << "\nadc_channel=" << adcChannel
        << "\nhost_timebase=steady_clock_us_from_session_origin\ncard_watch_timebase=interrupt_tick_u32"
        << "\ncurrent_unit=raw\nunloaded_pulse=" << unloadedPulse << "\npreload_low_pulse=" << preloadLowPulse
        << "\npreload_high_pulse=" << preloadHighPulse << "\nsite_lower_pulse=" << siteLower
        << "\nsite_upper_pulse=" << siteUpper << "\nposition_margin_pulse=" << positionMargin
        << "\ntransfer_speed_mm_s=" << transferSpeed << "\ntransfer_acceleration_mm_s2=" << transferAcc
        << "\ncycle_count=" << timingCycles.size() << "\nmax_cycle_speed_mm_s=" << maxCycleSpeed
        << "\npre_hold_ms=" << preHold.count() << "\ntop_hold_ms=" << topHold.count()
        << "\nbottom_hold_ms=" << bottomHold.count() << "\nwatch_read_capacity=" << watchReadCapacity
        << "\nwatch_interval=" << interval << "\nmonitor_max_gap_ms=" << monitorGap.count()
        << "\nmonitor_requested_ms=" << sampleWait.count() << "\nplanner_speed_margin_mm_s=" << speedMargin
        << "\nendpoint_confirmation_samples=3\nendpoint_span_limit_pulse=" << tailSpanPulse
        << "\nendpoint_input=encoder_position,planner_position,planner_velocity,moving_flag"
        << "\nsoft_spring_safety_v=" << softSpringSafetyAdcV << "\nadc_saturation_v=" << adcSaturationV << '\n';
}

State preflight(Recorder& card, Axis& motor, std::ostream& log, double& followLimit) {
    require(!stopRequested(), "Operator stop");
    card.connect();
    require(verifyCorePeriod(card, log) == corePeriod, "Core period is not 50000 ns");
    double filter = 0;
    card.check("GTN_GetAdcFilterPrm", GTN_GetAdcFilterPrm(core, adcChannel, &filter));
    require(std::isfinite(filter), "Invalid AI1 filter coefficient");
    log << "adc_filter_coefficient=" << filter << '\n';
    followLimit = configureFollowLimit(card, motor, log);
    const auto initial = motor.feedback();
    const auto adc = readAdc();
    log << "initial.encoder_pulse=" << initial.x << "\ninitial.planner_pulse=" << initial.planX
        << "\ninitial.encoder_velocity=" << initial.v << "\ninitial.planner_velocity=" << initial.planV
        << "\ninitial.mode=" << initial.mode << "\ninitial.planner=" << initial.planner
        << "\ninitial.status=" << initial.status << "\ninitial.enabled=" << bool(initial.status & enableMask)
        << "\ninitial.fault_bits=" << (initial.status & faultMask) << "\ninitial.limit_plus=" << initial.plus
        << "\ninitial.limit_minus=" << initial.minus << "\ninitial.following_error_pulse=" << initial.error
        << "\ninitial.adc_v=" << adc.volts << "\ninitial.adc_clock_raw=" << adc.clock
        << "\ninitial.adc_rc=" << adc.rc << '\n';
    motor.validate(initial);
    checkFollow(initial, followLimit);
    require(initial.idle() && std::abs(initial.planV) <= velocityTol, "Axis is not stationary");
    require(validVoltage(adc.rc, adc.volts), "AI1 read or voltage guard failed");
    double smooth = 0, abrupt = 0;
    card.check("GTN_GetStopDec", GTN_GetStopDec(core, axis, &smooth, &abrupt));
    require(std::isfinite(abrupt) && abrupt > 0, "Invalid abrupt stop deceleration");
    const auto reserve = stoppingReserve(followLimit, smooth);
    log << "smooth_stop_dec_pulse_ms2=" << smooth << "\nabrupt_stop_dec_pulse_ms2=" << abrupt
        << "\nstop_reserve_pulse=" << reserve
        << "\npath_with_reserve_lower=" << std::min(initial.x, double(unloadedPulse)) - reserve
        << "\npath_with_reserve_upper=" << std::max(initial.x, double(preloadHighPulse)) + reserve << '\n';
    checkEnvelope(initial.x, reserve);
    const auto timer = card.info("preflight_timer");
    const auto background = card.info("preflight_background", WATCH_GROUP_BACKGROUND);
    require(!timer.enable && !timer.run && !background.enable && !background.run,
            "Timer or Background Watch group is active");
    return initial;
}

int runPreflight() {
    const auto root = projectRoot(L"ZRForceAcquisition.vcxproj");
    const auto id = sessionId("Z-P4-0-TIM-RO_");
    auto log = createFile(root / L"manifest" / (id + ".txt"));
    startManifest(log, id, "preflight", "read_only");
    Recorder card(log);
    Axis motor(card, log);
    auto followLimit = followLimitMax;
    bool complete = false;
    try {
        preflight(card, motor, log, followLimit);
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

using MarkEvent = std::function<void(const std::string&)>;

void timedHold(Axis& motor, long target, std::chrono::milliseconds duration, const std::string& phase,
               const MarkEvent& mark = {}) {
    if (mark) mark(phase + "_begin");
    const auto deadline = Clock::now() + duration;
    while (true) {
        const auto state = motor.read();
        require(!(state.status & movingMask) && std::abs(state.planV) <= velocityTol &&
                std::abs(state.x - target) <= positionMargin, "Position or planner motion during hold");
        const auto now = Clock::now();
        if (now >= deadline) break;
        std::this_thread::sleep_until(std::min(deadline, now + sampleWait));
    }
    if (mark) mark(phase + "_end");
}

void moveAxis(Axis& motor, std::ostream& log, long from, long target, double speed, double acc,
              const std::string& role, const MarkEvent& mark = {}, const std::string& recordPrefix = {}) {
    confirmEndpoint(motor, from);
    motor.setTrap(target, speed, acc, log, (recordPrefix + role).c_str(), corePeriod);
    confirmEndpoint(motor, from);
    if (mark) mark(role + "_before");
    motor.issue();
    if (mark) mark(role + "_after");
    const auto deadline = Clock::now() + std::chrono::duration<double>(std::abs(mm(target - from)) / speed + 4.0);
    // The continuous monitor enforces the wider running envelope. The shared
    // settle routine then confirms three endpoint samples and clears the active move.
    while (Clock::now() < deadline) {
        if (atEndpoint(motor.read(), target)) {
            const auto remaining = std::chrono::duration<double>(deadline - Clock::now()).count();
            motor.settle(from, target, remaining, nullptr, role.c_str());
            confirmEndpoint(motor, target);
            if (mark) mark(role + "_settled");
            return;
        }
        std::this_thread::sleep_for(sampleWait);
    }
    throw std::runtime_error("arrival_timeout");
}

struct CycleFiles {
    CycleFiles(const fs::path& raw, const std::string& name)
        : watch(raw / (name + ".watch.csv")), batches(raw / (name + ".batches.csv")),
          events(raw / (name + ".events.csv")) {}
    fs::path watch, batches, events;
};

struct EventMark {
    std::string name;
    Tick tick;
};

void saveWatchRows(std::ostream& raw, const Columns& columns) {
    std::size_t rows = 0;
    for (const auto& column : columns) rows = std::max(rows, column.size());
    for (std::size_t frame = 0; frame < rows; ++frame) {
        raw << frame;
        for (const auto& column : columns) {
            raw << ',';
            if (frame < column.size()) raw << column[frame];
        }
        raw << '\n';
    }
}

double platformMedian(const Columns& columns, Tick end, std::chrono::milliseconds duration) {
    const auto firstTick = decodeTick(columns[0].front());
    const auto stop = end - firstTick;
    const auto count = static_cast<Tick>(duration.count() * 1000000 / corePeriod);
    require(stop >= count && stop < columns[0].size(), "Platform is outside the Watch window");
    const auto& ai = columns[5];
    std::vector<double> tail(ai.begin() + (stop - count), ai.begin() + stop);
    std::sort(tail.begin(), tail.end());
    return (tail[(count - 1) / 2] + tail[count / 2]) / 2;
}

struct CycleSummary {
    std::size_t frames;
    double ms, aiLow, aiHigh;
};

CycleSummary captureCycle(Recorder& card, Axis& motor, std::ostream& log, const CycleFiles& files,
                          const CycleSpec& cycle, const std::string& key, Clock::time_point origin,
                          Clock::time_point& previousMonitor, double followLimit, std::string& phase) {
    phase = key + "_prepare";
    confirmEndpoint(motor, preloadLowPulse);
    auto watch = createFile(files.watch);
    auto batches = createFile(files.batches);
    auto events = createFile(files.events);
    watch << watchHeader << '\n';
    batches << "column,channel_code,host_read_begin_us,host_read_end_us,frames,rc,overflow\n";
    events << "event,card_clock_ms,card_tick,host_us\n";
    log << key << ".speed_mm_s=" << cycle.speedMmS << '\n' << key << ".acceleration_mm_s2=" << cycle.accMmS2 << '\n';

    const auto atSetup = motor.feedback();
    motor.validate(atSetup);
    checkFollow(atSetup, followLimit);
    require(atEndpoint(atSetup, preloadLowPulse), "Left the preload point during Watch preparation");
    require(!stopRequested(), "Operator stop");
    card.configure(watchChannels);
    previousMonitor = {};  // Files and Watch configuration were prepared with the axis parked.
    confirmEndpoint(motor, preloadLowPulse);

    std::vector<EventMark> marks;
    marks.reserve(12);
    const MarkEvent mark = [&](const std::string& name) {
        const auto label = key + '.' + name;
        const auto clock = readClock(card, log, label);
        events << name << ',' << clock.ms << ',' << clock.tick << ',' << elapsedUs(origin) << '\n';
        marks.push_back({name, clock.tick});
    };
    bool mayBeRunning = false;
    const auto before = readClock(card, log, key + ".watch_before");
    const auto freezeAndRead = [&](bool accept) -> Columns {
        card.stop();
        mayBeRunning = false;
        CardClock after{};
        TWatchInfo stopped{};
        std::exception_ptr snapshotFailure;
        try {
            after = readClock(card, log, key + ".watch_after");
            stopped = card.info(key + ".stopped");
        } catch (...) {
            snapshotFailure = std::current_exception();
        }

        auto data = readColumns(log, batches, origin, watchReadCapacity, watchChannels);
        TWatchInfo afterRead{};
        if (accept && !snapshotFailure) {
            try {
                afterRead = card.info(key + ".after_read");
            } catch (...) {
                snapshotFailure = std::current_exception();
            }
        }
        saveWatchRows(watch, data.columns);
        watch.close();
        batches.close();
        events.close();
        const auto count = data.columns.front().size();
        log << key << ".watch_frames=" << count << '\n';
        if (!accept) return std::move(data.columns);
        if (snapshotFailure) std::rethrow_exception(snapshotFailure);
        require(data.aligned && !stopped.run && !afterRead.run && stopped.varCount == watchChannels.size() &&
                afterRead.varCount == stopped.varCount && afterRead.time == stopped.time &&
                afterRead.head == stopped.head && stopped.time == count,
                "Watch incomplete, truncated or changed during readback");
        const auto gaps = countDiscontinuities(data.columns, before.tick, after.tick);
        log << key << ".watch_discontinuities=" << gaps << '\n'
            << key << ".watch_span_ns=" << static_cast<Ns>(count - 1) * corePeriod << '\n';
        require(gaps == 0, "Watch tick discontinuity");
        const auto first = decodeTick(data.columns[0].front());
        require(marks.size() == 12, "Missing phase events");
        Tick previous = 0;
        for (const auto& item : marks) {
            const auto index = item.tick - first;
            require(index >= previous && index < count, "Event tick is out of order or absent from Watch");
            previous = index;
        }
        return std::move(data.columns);
    };

    try {
        require(!stopRequested(), "Operator stop");
        mayBeRunning = true;
        card.start();
        auto started = card.info(key + ".started");
        require(started.run && started.varCount == watchChannels.size() && started.interval == interval &&
                started.mode == WATCH_MODE_STATIC, "Watch did not start as configured");
        if (started.time == 0) {
            std::this_thread::sleep_for(sampleWait);
            confirmEndpoint(motor, preloadLowPulse);
            started = card.info(key + ".first_frame");
            require(started.run && started.time > 0, "Watch started without frames");
        }
        phase = key + "_pre_hold";
        timedHold(motor, preloadLowPulse, preHold, "pre_hold", mark);
        phase = key + "_press";
        moveAxis(motor, log, preloadLowPulse, preloadHighPulse, cycle.speedMmS, cycle.accMmS2, "press", mark, key + ".");
        phase = key + "_top_hold";
        timedHold(motor, preloadHighPulse, topHold, "top_hold", mark);
        phase = key + "_release";
        moveAxis(motor, log, preloadHighPulse, preloadLowPulse, cycle.speedMmS, cycle.accMmS2, "release", mark, key + ".");
        phase = key + "_bottom_hold";
        timedHold(motor, preloadLowPulse, bottomHold, "bottom_hold", mark);
        confirmEndpoint(motor, preloadLowPulse);
        auto columns = freezeAndRead(true);
        const auto eventTick = [&](const char* name) {
            const auto item = std::find_if(marks.begin(), marks.end(), [&](const auto& m) { return m.name == name; });
            require(item != marks.end(), "Missing platform end event");
            return item->tick;
        };
        const auto count = columns.front().size();
        const CycleSummary summary{count, static_cast<double>(count - 1) * corePeriod / 1e6,
                                   platformMedian(columns, eventTick("bottom_hold_end"), 400ms),
                                   platformMedian(columns, eventTick("top_hold_end"), 400ms)};
        previousMonitor = {};  // A stationary axis permits synchronous Watch batch reads and disk writes.
        return summary;
    } catch (...) {
        motor.abort(log);
        if (mayBeRunning) {
            try { freezeAndRead(false); }
            catch (const std::exception& error) { log << key << ".partial_watch_error=" << error.what() << '\n'; }
        }
        throw;
    }
}

int runTiming(bool authorized) {
    const auto root = projectRoot(L"ZRForceAcquisition.vcxproj");
    const auto raw = root / L"data/raw";
    const auto id = sessionId("Z-P4-0-TIM_");
    const auto monitorPath = raw / (id + ".monitor.csv");
    auto log = createFile(root / L"manifest" / (id + ".txt"));
    startManifest(log, id, "timing", authorized ? "authorized" : "confirmed_y");
    auto monitor = createFile(monitorPath);
    monitor << "phase,host_us,encoder_pulse,encoder_velocity,planner_pulse,planner_velocity,status,mode,"
               "planner_mode,limit_plus,limit_minus,following_error_pulse,adc_clock_raw,adc_v,adc_rc\n";

    const auto origin = Clock::now();
    Recorder card(log);
    Clock::time_point previousMonitor{};
    double minimum = siteLower, maximum = siteUpper, followLimit = followLimitMax;
    double activeSpeedCap = transferSpeed;
    std::string phase = "initial";
    Axis motor(card, log, [&](const State& state) {
        require(!stopRequested(), "Operator stop");
        const auto now = Clock::now();
        if (previousMonitor != Clock::time_point{} && now - previousMonitor > monitorGap) {
            log << "monitor_gap_phase=" << phase << "\nmonitor_gap_us="
                << std::chrono::duration_cast<std::chrono::microseconds>(now - previousMonitor).count() << '\n';
            throw std::runtime_error("Monitor gap exceeded 50 ms");
        }
        previousMonitor = now;
        require(state.x >= minimum && state.x <= maximum && validSpeed(state.planV, activeSpeedCap),
                "Position or planner velocity outside monitor envelope");
        checkFollow(state, followLimit);
        const auto adc = readAdc();
        monitor << phase << ',' << elapsedUs(origin) << ',' << state.x << ',' << state.v << ',' << state.planX
                << ',' << state.planV << ',' << state.status << ',' << state.mode << ',' << state.planner
                << ',' << state.plus << ',' << state.minus << ',' << state.error
                << ',' << adc.clock << ',' << adc.volts << ',' << adc.rc << '\n';
        require(validVoltage(adc.rc, adc.volts), "AI1 read or voltage guard failed");
    });

    std::vector<CycleFiles> files;
    files.reserve(timingCycles.size());
    bool complete = false;
    try {
        const auto initial = preflight(card, motor, log, followLimit);
        minimum = std::min(initial.x, double(unloadedPulse)) - positionMargin;
        maximum = std::max(initial.x, double(preloadHighPulse)) + positionMargin;
        phase = "initial_transfer";
        if (!atEndpoint(initial, preloadLowPulse)) {
            moveAxis(motor, log, pulse(mm(initial.x)), preloadLowPulse, transferSpeed, transferAcc, phase);
        }
        phase = "initial_preload_hold";
        timedHold(motor, preloadLowPulse, preHold, phase);
        confirmEndpoint(motor, preloadLowPulse);
        minimum = preloadLowPulse - positionMargin;
        maximum = preloadHighPulse + positionMargin;

        for (const auto& cycle : timingCycles) {
            const auto key = "cycle0" + std::to_string(cycle.cycleIndex);
            activeSpeedCap = cycle.speedMmS;
            files.emplace_back(raw, id + '_' + key);
            log << key << ".trial_id=" << id << '_' << key << '\n' << key << ".attempt=1\n";
            const auto summary = captureCycle(card, motor, log, files.back(), cycle, key, origin,
                                              previousMonitor, followLimit, phase);
            phase = key + "_post_read";
            confirmEndpoint(motor, preloadLowPulse);
            std::cout << "第 " << cycle.cycleIndex << "/5 趟完成，" << cycle.speedMmS << " mm/s，"
                      << summary.frames << " 帧，" << summary.ms / 1000 << " s，平台 AI 中位数 "
                      << summary.aiLow << " / " << summary.aiHigh << " SDK。\n" << std::flush;
        }

        phase = "return_to_unloaded";
        minimum = unloadedPulse - positionMargin;
        maximum = preloadHighPulse + positionMargin;
        activeSpeedCap = transferSpeed;
        moveAxis(motor, log, preloadLowPulse, unloadedPulse, transferSpeed, transferAcc, phase);
        const auto returned = motor.read();
        require(atEndpoint(returned, unloadedPulse), "Final unloaded position was not confirmed");
        log << "returned.encoder_pulse=" << returned.x << "\nreturned.planner_pulse=" << returned.planX << '\n';
        monitor.close();
        complete = true;
    } catch (const std::exception& error) {
        motor.abort(log);
        log << "error=" << error.what() << '\n';
        std::cerr << error.what() << '\n';
    }
    card.cleanup();
    complete = complete && card.cleanupOk;
    try {
        if (monitor.is_open()) monitor.close();
        for (const auto& capture : files) {
            for (const auto& path : {capture.watch, capture.batches, capture.events}) {
                if (fs::exists(path)) logHash(log, path);
            }
        }
        logHash(log, monitorPath);
    } catch (const std::exception& error) {
        log << "archive_error=" << error.what() << '\n';
        std::cerr << error.what() << '\n';
        complete = false;
    }
    log << "outcome=" << (complete ? "complete" : "incomplete") << '\n' << std::flush;
    std::cout << "会话 " << id << (complete ? " 完成，已退回停泊点并关闭控制卡。\n" : " 未完成，已保留可用记录。\n");
    return complete ? 0 : 1;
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
        const bool authorized = argc == 3 && action == "--run" && std::string(argv[2]) == "--authorized";
        require(interactive || authorized || (argc == 2 && (action == "--preflight" || action == "--run")),
                "Unknown argument");
        require(SetConsoleCtrlHandler(onCtrl, TRUE), "Cannot install console cancellation handler");
        if (action == "--preflight") return runPreflight();
        printPlan(std::cout);
        if (!authorized) {
            std::cout << "核对 Z 轴、R 轴、限位、急停、抱闸及弹簧工装。Watch 会覆盖空闲 Timer 组原有记录。\n"
                         "输入 Y 开始，其他任意输入退出 > " << std::flush;
            std::string input;
            if (!readLine(input) || (input != "Y" && input != "y")) return 0;
        }
        const int code = runTiming(authorized);
        pauseIfInteractive();
        return code;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        pauseIfInteractive();
        return 1;
    }
}
