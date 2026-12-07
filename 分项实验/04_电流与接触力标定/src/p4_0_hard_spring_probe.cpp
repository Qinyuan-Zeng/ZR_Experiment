#include "matched_motion.hpp"
#include <bcrypt.h>

#pragma comment(lib, "bcrypt.lib")
#pragma comment(lib, "delayimp.lib")

namespace {
using namespace matched_motion;

constexpr char protocol[] = "Z-P4-0-HARD-01";
constexpr short adcChannel = 1;
constexpr Ns corePeriod = 50000;
constexpr long siteLower = 0, siteUpper = 25000, unloadedPulse = 15500;
constexpr double probeSpeed = 0.5, probeAcc = 20.0, transferSpeed = 2.0, transferAcc = 20.0;
constexpr double followLimitMax = 500.0, positionMargin = 20.0, speedMargin = 0.05;
constexpr double adcSaturationV = 9.90, hardSafetyAdcV = 3.90, unloadedCheckMaxV = 0.20;
constexpr double adcGfPerV = 97.48662478, adcGfIntercept = 0.020136, forceNPerGf = 0.00980665;
constexpr double aiGfPerSdk = 0.029752137374591762, aiGfIntercept = 0.011157704797483348;
constexpr double ampPerRaw = 0.0012;
constexpr int triggerConsecutiveSamples = 2;
constexpr auto monitorGap = 50ms, sampleWait = 5ms;
constexpr unsigned long watchReadCapacity = 600000UL;

const std::array<TWatchVar, 6> watchChannels{{
    {WATCH_VAR_PRF_LOOP, 1, 1}, {WATCH_VAR_ENC_POS, axis, 1}, {WATCH_VAR_ATL_TORQUE, axis, 1},
    {WATCH_VAR_PRF_POS, axis, 1}, {WATCH_VAR_PRF_VEL, axis, 1}, {WATCH_VAR_AI, adcChannel, 1},
}};
constexpr char watchHeader[] = "frame,card_tick_sdk,encoder_position_raw,current_feedback_raw,"
                              "planner_position_watch,planner_velocity_watch,ai_sdk";
using Columns = std::array<std::vector<double>, watchChannels.size()>;

struct ProbeMode {
    const char* name;
    double stopForceN, stopTriggerV;
    long maxCommandPulse;
    int preHoldMs, peakHoldMs, postHoldMs;
};

constexpr ProbeMode pilotMode{"pilot_1N", 1.0, 1.05, 18500, 1000, 1500, 1000};
constexpr ProbeMode fullMode{"full_3p2N", 3.2, 3.35, 20000, 1000, 2000, 1500};

struct ForceTrigger {
    int consecutive = 0;

    bool observe(double voltage, double threshold) {
        consecutive = voltage >= threshold ? consecutive + 1 : 0;
        return consecutive >= triggerConsecutiveSamples;
    }
};

double stoppingReserve(double followLimit, double smoothPulseMs2) {
    require(std::isfinite(smoothPulseMs2) && smoothPulseMs2 > 0, "Invalid smooth stop deceleration");
    const double velocityPulseMs = std::max(transferSpeed, probeSpeed) * pulsePerMm / 1000;
    return followLimit + positionMargin + velocityPulseMs * monitorGap.count()
           + velocityPulseMs * velocityPulseMs / (2 * smoothPulseMs2);
}

void checkEnvelope(double x, double reserve, const ProbeMode& mode) {
    require(std::isfinite(x) && std::isfinite(reserve) && reserve > 0 &&
            std::min(x, double(unloadedPulse)) - reserve >= siteLower &&
            std::max(x, double(mode.maxCommandPulse)) + reserve <= siteUpper,
            "Insufficient full-path stopping reserve within 0..25000 pulse");
}

bool validVoltage(short rc, double volts, double limit = hardSafetyAdcV) {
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
    out << "P4-0 硬弹簧慢速力保护扫测 " << protocol << '\n'
        << "从未接触位 15500 pulse 慢压，按力阈值或位移兜底停轴，保持后慢退回 15500 pulse。\n"
        << "起压前核对 |AI1| < 0.20 V。连续 2 次达到正向阈值执行正常平滑停轴。\n"
        << "扫测和回程 0.5 mm/s、20 mm/s²。初始转场 2.0 mm/s、20 mm/s²。\n"
        << "站点 0～25000 pulse，包络余量 20 pulse，跟随误差上限 500 pulse 或卡上更严值。\n"
        << "监控请求 5 ms、最大间隔 50 ms，规划速度上限为命令值 + 0.05 mm/s。\n"
        << "全程要求 |AI1| < 3.90 V 和 < 9.90 V。停车余量按 2.0 mm/s 和实读平滑减速度核算。\n"
        << "核 2，Z 轴 1，AI1，连续 50 us Watch，读盘容量 600000 帧/通道。\n"
        << "PRF_LOOP(1201), ENC_POS(30000), ATL_TORQUE(61201), PRF_POS(6000), PRF_VEL(6001), AI(33000)\n"
        << "模式 | 名义停轴力(N) | 停轴阈值(V) | 兜底(pulse) | 起点/峰值/回零保持(ms)\n";
    for (const auto& mode : {pilotMode, fullMode}) {
        out << mode.name << " | " << mode.stopForceN << " | " << mode.stopTriggerV << " | " << mode.maxCommandPulse
            << " | " << mode.preHoldMs << '/' << mode.peakHoldMs << '/' << mode.postHoldMs << '\n';
    }
}

void selfTest() {
    require(std::string(pilotMode.name) == "pilot_1N" && pilotMode.stopForceN == 1 && pilotMode.stopTriggerV == 1.05 &&
            pilotMode.maxCommandPulse == 18500 && pilotMode.preHoldMs == 1000 && pilotMode.peakHoldMs == 1500 &&
            pilotMode.postHoldMs == 1000 && std::string(fullMode.name) == "full_3p2N" && fullMode.stopForceN == 3.2 &&
            fullMode.stopTriggerV == 3.35 && fullMode.maxCommandPulse == 20000 && fullMode.preHoldMs == 1000 &&
            fullMode.peakHoldMs == 2000 && fullMode.postHoldMs == 1500 && unloadedPulse == 15500,
            "Probe mode table failed");
    const auto rejects = [](auto action) {
        try { action(); } catch (const std::runtime_error&) { return; }
        throw std::runtime_error("Expected invalid data to be rejected");
    };
    const auto reserve = stoppingReserve(followLimitMax, 0.5);
    require(reserve == 624 && stoppingReserve(300, 0.5) == 424, "Stop reserve failed");
    checkEnvelope(unloadedPulse, reserve, fullMode);
    checkEnvelope(24376, reserve, fullMode);
    rejects([&] { checkEnvelope(24377, reserve, fullMode); });
    rejects([&] { checkEnvelope(623, reserve, pilotMode); });
    rejects([] { stoppingReserve(followLimitMax, 0); });
    require(validVoltage(0, -0.199, unloadedCheckMaxV) && !validVoltage(0, 0.20, unloadedCheckMaxV) &&
            !validVoltage(0, -0.20, unloadedCheckMaxV), "Unloaded gate failed");
    for (const auto& mode : {pilotMode, fullMode}) {
        ForceTrigger gate;
        require(!gate.observe(mode.stopTriggerV, mode.stopTriggerV) &&
                !gate.observe(mode.stopTriggerV - 0.01, mode.stopTriggerV) &&
                !gate.observe(-mode.stopTriggerV, mode.stopTriggerV) &&
                !gate.observe(mode.stopTriggerV, mode.stopTriggerV) &&
                 gate.observe(mode.stopTriggerV + 0.01, mode.stopTriggerV), "Two-sample force trigger failed");
    }
    require(validVoltage(0, 3.89) && !validVoltage(0, 3.90) && !validVoltage(0, -3.90) &&
            validVoltage(0, 9.89, 10) && !validVoltage(0, 9.90, 10) && !validVoltage(1, 0) &&
            !validVoltage(0, std::numeric_limits<double>::quiet_NaN()), "Hard ADC guards failed");

    Columns columns{{{-2, 4294967295.0, 0, 1}, {10, 10, 10, 10}, {-1, 0, 1, -2},
                     {10, 10, 10, 10}, {0, 0, 0, 0}, {-5, 0, 7, 12}}};
    require(countDiscontinuities(columns, 4294967293u, 3) == 0, "Watch rollover failed");
    columns[0].back() = 3;
    require(countDiscontinuities(columns, 4294967293u, 3) == 1, "Watch gap detection failed");
    rejects([&] { countDiscontinuities(columns, 4294967293u, 2); });
    columns[5].pop_back();
    rejects([&] { countDiscontinuities(columns, 4294967293u, 3); });
    std::cout << "P4-0 hard spring offline self-test passed: modes, parking reserve, unloaded gate, "
                 "two-sample force trigger, hard ADC limits and Watch integrity. No SDK calls.\n";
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

void startManifest(std::ostream& log, const std::string& id, const char* entry, const ProbeMode& mode,
                   const char* confirmation) {
    log << "session_id=" << id << "\nprotocol=" << protocol << "\nentry=" << entry
        << "\nmode=" << mode.name << "\nconfirmation=" << confirmation << "\nbuild=" << __DATE__ << ' ' << __TIME__
        << "\ncore=" << core << "\naxis=" << axis << "\nadc_channel=" << adcChannel << "\nconnection=PCIe_5"
        << "\nhost_timebase=steady_clock_us_from_session_origin\ncard_watch_timebase=interrupt_tick_u32"
        << "\nunloaded_pulse=" << unloadedPulse << "\nmax_command_pulse=" << mode.maxCommandPulse
        << "\nsite_lower_pulse=" << siteLower << "\nsite_upper_pulse=" << siteUpper
        << "\nposition_margin_pulse=" << positionMargin << "\nprobe_speed_mm_s=" << probeSpeed
        << "\nprobe_acceleration_mm_s2=" << probeAcc << "\ntransfer_speed_mm_s=" << transferSpeed
        << "\ntransfer_acceleration_mm_s2=" << transferAcc
        << "\nstop_force_nominal_n=" << mode.stopForceN << "\nstop_trigger_v=" << mode.stopTriggerV
        << "\ntrigger_samples=" << triggerConsecutiveSamples
        << "\nunloaded_max_v=" << unloadedCheckMaxV << "\nhard_safety_v=" << hardSafetyAdcV
        << "\nadc_saturation_v=" << adcSaturationV
        << "\npre_hold_ms=" << mode.preHoldMs << "\npeak_hold_ms=" << mode.peakHoldMs
        << "\npost_hold_ms=" << mode.postHoldMs << "\nmonitor_max_gap_ms=" << monitorGap.count()
        << "\nmonitor_request_ms=" << sampleWait.count()
        << "\nplanner_speed_margin_mm_s=" << speedMargin << "\nwatch_interval=" << interval
        << "\nwatch_read_capacity=" << watchReadCapacity << '\n' << std::flush;
}

State preflight(Recorder& card, Axis& motor, std::ostream& log, double& followLimit, const ProbeMode& mode) {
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
        << "\npath_with_reserve_upper=" << std::max(initial.x, double(mode.maxCommandPulse)) + reserve << '\n';
    checkEnvelope(initial.x, reserve, mode);
    const auto timer = card.info("preflight_timer");
    const auto background = card.info("preflight_background", WATCH_GROUP_BACKGROUND);
    require(!timer.enable && !timer.run && !background.enable && !background.run,
            "Timer or Background Watch group is active");
    return initial;
}

int runPreflight() {
    const auto root = projectRoot(L"ZRForceAcquisition.vcxproj");
    const auto id = sessionId("Z-P4-0-HARD-RO_");
    auto log = createFile(root / L"manifest" / (id + ".txt"));
    // Without a selected run, check the widest travel of the two modes.
    startManifest(log, id, "preflight", fullMode, "read_only");
    Recorder card(log);
    Axis motor(card, log);
    auto followLimit = followLimitMax;
    bool complete = false;
    try {
        preflight(card, motor, log, followLimit, fullMode);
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

double platformMedian(const Columns& columns, std::size_t column, Tick end, std::chrono::milliseconds duration) {
    const auto firstTick = decodeTick(columns[0].front());
    const auto stop = end - firstTick;
    const auto count = static_cast<Tick>(duration.count() * 1000000 / corePeriod);
    require(stop >= count && stop < columns[0].size(), "Platform is outside the Watch window");
    const auto& values = columns[column];
    std::vector<double> tail(values.begin() + (stop - count), values.begin() + stop);
    std::sort(tail.begin(), tail.end());
    return (tail[(count - 1) / 2] + tail[count / 2]) / 2;
}

double adcForceGf(double volts) {
    return adcGfPerV * volts + adcGfIntercept;
}

struct PressResult {
    State state;
    const char* reason;
};

PressResult guardedPress(Axis& motor, std::ostream& log, const ProbeMode& mode,
                         const MarkEvent& mark, const Adc& latest, Clock::time_point& previousMonitor,
                         const std::function<void()>& verifyBraking) {
    confirmEndpoint(motor, unloadedPulse);
    motor.setTrap(mode.maxCommandPulse, probeSpeed, probeAcc, log, "press", corePeriod);
    confirmEndpoint(motor, unloadedPulse);
    require(validVoltage(latest.rc, latest.volts, unloadedCheckMaxV), "Unloaded AI1 check failed before press");
    log << "unloaded_preissue_v=" << latest.volts << '\n';
    mark("press_before");
    motor.issue();
    mark("press_after");
    ForceTrigger trigger;
    int arrived = 0;
    const auto deadline = Clock::now() +
        std::chrono::duration<double>(std::abs(mm(mode.maxCommandPulse - unloadedPulse)) / probeSpeed + 5.0);

    while (Clock::now() < deadline) {
        const auto state = motor.read();
        if (trigger.observe(latest.volts, mode.stopTriggerV)) {
            mark("force_trigger");
            const auto gf = adcForceGf(latest.volts);
            const auto triggerVolts = latest.volts;
            std::exception_ptr brakeFailure;
            const auto stopped = motor.abort(log, [&] {
                // The stop is already active. Preserve any protection failure
                // recorded while the SDK helper waits for stationary feedback.
                try { verifyBraking(); }
                catch (...) { if (!brakeFailure) brakeFailure = std::current_exception(); }
            });
            log << "force_triggered=1\ntrigger_encoder_pulse=" << state.x << "\ntrigger_adc_v=" << triggerVolts
                << "\ntrigger_est_gf=" << gf << "\ntrigger_est_n=" << gf * forceNPerGf << '\n';
            require(stopped, "Force-trigger smooth stop unconfirmed");
            previousMonitor = {};
            if (brakeFailure) std::rethrow_exception(brakeFailure);
            const auto parked = motor.read();
            confirmEndpoint(motor, std::lround(parked.x));
            mark("press_stopped");
            return {motor.read(), "force_threshold"};
        }

        arrived = atEndpoint(state, mode.maxCommandPulse) ? arrived + 1 : 0;
        if (arrived == 3) {
            const auto remaining = std::chrono::duration<double>(deadline - Clock::now()).count();
            motor.settle(unloadedPulse, mode.maxCommandPulse, remaining, nullptr, "press_end");
            confirmEndpoint(motor, mode.maxCommandPulse);
            mark("force_trigger_and_press_stopped");
            log << "force_triggered=0\n";
            return {motor.read(), "reached_max_command_pulse"};
        }
        std::this_thread::sleep_for(sampleWait);
    }
    throw std::runtime_error("Press arrival or force threshold timed out");
}

int runProbe(const ProbeMode& mode, bool authorized) {
    const auto root = projectRoot(L"ZRForceAcquisition.vcxproj");
    const auto raw = root / L"data/raw";
    const auto id = sessionId("Z-P4-0-HARD_");
    const auto monitorPath = raw / (id + ".monitor.csv");
    const auto watchPath = raw / (id + ".watch.csv");
    const auto batchPath = raw / (id + ".batches.csv");
    const auto eventPath = raw / (id + ".events.csv");
    auto log = createFile(root / L"manifest" / (id + ".txt"));
    startManifest(log, id, "probe", mode, authorized ? "authorized" : "confirmed_y");
    auto monitor = createFile(monitorPath);
    auto watch = createFile(watchPath);
    auto batches = createFile(batchPath);
    auto events = createFile(eventPath);
    monitor << "phase,host_us,encoder_pulse,encoder_velocity,planner_pulse,planner_velocity,status,mode,"
               "planner_mode,limit_plus,limit_minus,following_error_pulse,adc_clock_raw,adc_v,adc_rc\n";
    watch << watchHeader << '\n';
    batches << "column,channel_code,host_read_begin_us,host_read_end_us,frames,rc,overflow\n";
    events << "event,card_clock_ms,card_tick,host_us\n";

    const auto origin = Clock::now();
    Recorder card(log);
    Clock::time_point previousMonitor{};
    double minimum = siteLower, maximum = siteUpper, followLimit = followLimitMax;
    double activeSpeedCap = transferSpeed;
    std::string phase = "initial";
    Adc latest;
    const auto checkSample = [&](const State& state, const std::string& label) {
        latest = readAdc();
        require(validVoltage(latest.rc, latest.volts), "AI1 read failed or hard safety voltage reached");
        monitor << label << ',' << elapsedUs(origin) << ',' << state.x << ',' << state.v << ',' << state.planX
                << ',' << state.planV << ',' << state.status << ',' << state.mode << ',' << state.planner
                << ',' << state.plus << ',' << state.minus << ',' << state.error
                << ',' << latest.clock << ',' << latest.volts << ',' << latest.rc << '\n';
        require(state.x >= minimum && state.x <= maximum && validSpeed(state.planV, activeSpeedCap),
                "Position or planner velocity outside monitor envelope");
        checkFollow(state, followLimit);
    };
    Axis motor(card, log, [&](const State& state) {
        require(!stopRequested(), "Operator stop");
        const auto now = Clock::now();
        if (previousMonitor != Clock::time_point{} && now - previousMonitor > monitorGap) {
            log << "monitor_gap_phase=" << phase << "\nmonitor_gap_us="
                << std::chrono::duration_cast<std::chrono::microseconds>(now - previousMonitor).count() << '\n';
            throw std::runtime_error("Monitor gap exceeded 50 ms");
        }
        previousMonitor = now;
        checkSample(state, phase);
    });

    std::vector<EventMark> marks;
    marks.reserve(13);
    std::ostringstream eventRows, eventLog;
    const auto saveEvents = [&] {
        log << eventLog.str();
        events << eventRows.str();
        events.close();
    };
    const MarkEvent mark = [&](const std::string& name) {
        const bool coincident = name == "force_trigger_and_press_stopped";
        const auto label = coincident ? std::string("force_trigger") : name;
        CardClock clock{};
        const auto tickRc = GTN_GetClockHighPrecision(core, &clock.tick);
        const auto host = elapsedUs(origin);
        const auto clockRc = GTN_GetClock(core, &clock.ms);
        eventLog << label << ".GTN_GetClockHighPrecision.rc=" << tickRc << '\n'
                 << label << ".GTN_GetClock.rc=" << clockRc << '\n';
        require(tickRc == 0 && clockRc == 0, "Phase event clock read failed");
        // Hold the trigger timestamp in memory so file I/O cannot delay GTN_Stop.
        eventLog << label << ".clock_ms=" << clock.ms << '\n' << label << ".clock_tick=" << clock.tick << '\n';
        eventRows << label << ',' << clock.ms << ',' << clock.tick << ',' << host << '\n';
        marks.push_back({label, clock.tick});
        if (coincident) {
            eventLog << "press_stopped.clock_ms=" << clock.ms << "\npress_stopped.clock_tick=" << clock.tick << '\n';
            eventRows << "press_stopped," << clock.ms << ',' << clock.tick << ',' << host << '\n';
            marks.push_back({"press_stopped", clock.tick});
        }
    };
    bool mayBeRunning = false, complete = false;
    CardClock before{};
    const auto freezeAndRead = [&](bool accept) -> Columns {
        card.stop();
        mayBeRunning = false;
        CardClock after{};
        TWatchInfo stopped{}, afterRead{};
        std::exception_ptr snapshotFailure;
        try {
            after = readClock(card, log, "watch_after");
            stopped = card.info("stopped");
        } catch (...) {
            snapshotFailure = std::current_exception();
        }
        auto data = readColumns(log, batches, origin, watchReadCapacity, watchChannels);
        if (accept && !snapshotFailure) {
            try { afterRead = card.info("after_read"); }
            catch (...) { snapshotFailure = std::current_exception(); }
        }
        saveWatchRows(watch, data.columns);
        watch.close();
        batches.close();
        saveEvents();
        const auto count = data.columns.front().size();
        log << "watch_frames=" << count << '\n';
        if (!accept) return std::move(data.columns);
        if (snapshotFailure) std::rethrow_exception(snapshotFailure);
        require(data.aligned && !stopped.run && !afterRead.run && stopped.varCount == watchChannels.size() &&
                afterRead.varCount == stopped.varCount && afterRead.time == stopped.time &&
                afterRead.head == stopped.head && stopped.time == count,
                "Watch incomplete, truncated or changed during readback");
        const auto gaps = countDiscontinuities(data.columns, before.tick, after.tick);
        log << "watch_discontinuities=" << gaps << "\nwatch_span_ns=" << static_cast<Ns>(count - 1) * corePeriod << '\n';
        require(gaps == 0, "Watch tick discontinuity");
        const auto first = decodeTick(data.columns[0].front());
        require(marks.size() == 13, "Missing phase events");
        Tick previous = 0;
        for (const auto& item : marks) {
            const auto index = item.tick - first;
            require(index >= previous && index < count, "Event tick is out of order or absent from Watch");
            previous = index;
        }
        return std::move(data.columns);
    };

    long stoppedPulse = 0;
    const char* stopReason = "";
    std::size_t frames = 0;
    double peakGf = 0, zeroDriftGf = 0, peakCurrent = 0, heldCurrent = 0;
    try {
        const auto initial = preflight(card, motor, log, followLimit, mode);
        minimum = std::min(initial.x, double(unloadedPulse)) - positionMargin;
        maximum = std::max(initial.x, double(mode.maxCommandPulse)) + positionMargin;
        phase = "initial_transfer";
        if (!atEndpoint(initial, unloadedPulse)) {
            moveAxis(motor, log, pulse(mm(initial.x)), unloadedPulse, transferSpeed, transferAcc, phase);
        }
        confirmEndpoint(motor, unloadedPulse);
        log << "unloaded_start_v=" << latest.volts << '\n';
        require(validVoltage(latest.rc, latest.volts, unloadedCheckMaxV), "Unloaded AI1 check failed at 15500 pulse");

        minimum = unloadedPulse - positionMargin;
        maximum = mode.maxCommandPulse + positionMargin;
        activeSpeedCap = probeSpeed;
        phase = "watch_setup";
        require(!stopRequested(), "Operator stop");
        card.configure(watchChannels);
        previousMonitor = {};
        confirmEndpoint(motor, unloadedPulse);
        before = readClock(card, log, "watch_before");
        require(!stopRequested(), "Operator stop");
        mayBeRunning = true;
        card.start();
        auto started = card.info("started");
        require(started.run && started.varCount == watchChannels.size() && started.interval == interval &&
                started.mode == WATCH_MODE_STATIC, "Watch did not start as configured");
        if (!started.time) {
            std::this_thread::sleep_for(sampleWait);
            motor.read();
            started = card.info("first_frame");
            require(started.run && started.time > 0, "Watch started without frames");
        }

        phase = "pre_hold";
        timedHold(motor, unloadedPulse, std::chrono::milliseconds(mode.preHoldMs), phase, mark);
        phase = "press";
        const auto result = guardedPress(motor, log, mode, mark, latest, previousMonitor, [&] {
            const auto state = motor.feedback();
            motor.validate(state);
            checkSample(state, "force_braking");
        });
        stoppedPulse = std::lround(result.state.x);
        stopReason = result.reason;
        log << "stop_reason=" << stopReason << "\nstopped_pulse=" << stoppedPulse << "\nstopped_adc_v=" << latest.volts << '\n';

        std::cout << ">>> 已停稳于 " << stoppedPulse << " pulse（AI1≈" << latest.volts << " V / 约 "
                  << adcForceGf(latest.volts) << " g），保持 " << mode.peakHoldMs / 1000.0
                  << " s，可核对仪表示值。\n" << std::flush;
        phase = "peak_hold";
        timedHold(motor, stoppedPulse, std::chrono::milliseconds(mode.peakHoldMs), phase, mark);

        phase = "return";
        const auto actualStart = motor.read();
        require(std::abs(actualStart.x - actualStart.planX) <= 10, "Feedback and planner differ before return");
        if (stoppedPulse > unloadedPulse) {
            moveAxis(motor, log, stoppedPulse, unloadedPulse, probeSpeed, probeAcc, phase, mark);
        } else {
            confirmEndpoint(motor, unloadedPulse);
            mark("return_before");
            mark("return_after");
            mark("return_settled");
            log << "return_no_motion=1\n";
        }
        phase = "post_hold";
        timedHold(motor, unloadedPulse, std::chrono::milliseconds(mode.postHoldMs), phase, mark);
        confirmEndpoint(motor, unloadedPulse);
        const auto parked = motor.read();
        require(atEndpoint(parked, unloadedPulse), "Final unloaded position was not confirmed");
        log << "returned.encoder_pulse=" << parked.x << "\nreturned.planner_pulse=" << parked.planX << '\n';

        auto columns = freezeAndRead(true);
        frames = columns.front().size();
        peakGf = aiGfPerSdk * platformMedian(columns, 5, marks[7].tick, 500ms) + aiGfIntercept;
        zeroDriftGf = aiGfPerSdk * (platformMedian(columns, 5, marks[12].tick, 500ms)
                                   - platformMedian(columns, 5, marks[1].tick, 500ms));
        heldCurrent = platformMedian(columns, 2, marks[7].tick, 500ms);
        peakCurrent = *std::max_element(columns[2].begin(), columns[2].end(),
                                       [](double a, double b) { return std::abs(a) < std::abs(b); });
        monitor.close();
        complete = true;
    } catch (const std::exception& error) {
        motor.abort(log);
        log << "error=" << error.what() << "\nlast_adc_v=" << latest.volts << "\nlast_adc_rc=" << latest.rc << '\n';
        std::cerr << error.what() << '\n';
        if (mayBeRunning) {
            try { freezeAndRead(false); }
            catch (const std::exception& captureError) { log << "partial_watch_error=" << captureError.what() << '\n'; }
        }
    }

    card.cleanup();
    complete = complete && card.cleanupOk;
    try {
        if (monitor.is_open()) monitor.close();
        if (watch.is_open()) watch.close();
        if (batches.is_open()) batches.close();
        if (events.is_open()) saveEvents();
        for (const auto& path : {monitorPath, watchPath, batchPath, eventPath}) logHash(log, path);
    } catch (const std::exception& error) {
        log << "archive_error=" << error.what() << '\n';
        std::cerr << error.what() << '\n';
        complete = false;
    }
    log << "outcome=" << (complete ? "complete" : "incomplete") << '\n' << std::flush;
    if (complete) {
        std::cout << "会话 " << id << " 完成，已退回 15500 pulse 并断开控制卡。\n"
                  << "停轴原因 " << stopReason << "，停稳位置 " << stoppedPulse << " pulse，总帧数 " << frames << "。\n"
                  << "峰值保持力中位数 " << peakGf << " gf / " << peakGf * forceNPerGf << " N，"
                  << "反馈电流绝对峰值（带符号）" << peakCurrent << " raw / " << peakCurrent * ampPerRaw
                  << " A，峰值平台电流 " << heldCurrent << " raw，回零偏移 " << zeroDriftGf << " gf。\n";
    } else {
        std::cout << "会话 " << id << " 未完成，已保留可用记录。\n";
    }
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
        if (argc == 2 && action == "--plan") { printPlan(std::cout); return 0; }
        if (argc == 2 && action == "--self-test") { selfTest(); return 0; }
        const bool pilot = action == "--pilot", full = action == "--full";
        const bool authorized = argc == 3 && (pilot || full) && std::string(argv[2]) == "--authorized";
        require(interactive || authorized || (argc == 2 && (pilot || full || action == "--preflight")),
                "Unknown argument");
        require(SetConsoleCtrlHandler(onCtrl, TRUE), "Cannot install console cancellation handler");
        if (action == "--preflight") return runPreflight();

        printPlan(std::cout);
        const ProbeMode* mode = pilot ? &pilotMode : &fullMode;
        std::string input;
        if (interactive) {
            std::cout << "请选择模式：1 首件浅压试探 (1.0 N 停轴，约 10 s) | "
                         "2 全量程特性扫测 (3.2 N 停轴，约 18 s) | Q 退出 > " << std::flush;
            if (!readLine(input) || (input != "1" && input != "2")) return 0;
            mode = input == "1" ? &pilotMode : &fullMode;
        }
        if (!authorized) {
            std::cout << "所选模式 " << mode->name << "。Watch 会覆盖空闲 Timer 组原有记录。\n"
                         "核对硬弹簧对中、Z/R 轴、限位、急停及抱闸后输入 Y 开始，其他任意输入退出 > " << std::flush;
            if (!readLine(input) || (input != "Y" && input != "y")) return 0;
        }
        const auto code = runProbe(*mode, authorized);
        pauseIfInteractive();
        return code;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        pauseIfInteractive();
        return 1;
    }
}
