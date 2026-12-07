#include "matched_motion.hpp"
#include <bcrypt.h>

#pragma comment(lib, "bcrypt.lib")
#pragma comment(lib, "delayimp.lib")

namespace {
using namespace matched_motion;

constexpr char protocol[] = "Z-P4-3-VAL-01";
constexpr short adcChannel = 1, pvtTable = 1;
constexpr Ns corePeriod = 50000;
constexpr long parkPulse = 10500, contactRiskPulse = 16000, maxPositionPulse = 18450;
constexpr double returnSpeed = 5, returnAcc = 100, transferSpeed = 2, transferAcc = 20;
constexpr double maxSpeed = 12.50, speedMargin = .15, followMax = 500, hardAdcV = 3.70, saturationV = 9.90;
constexpr int currentWarnRaw = 1333, currentAbortRaw = 1500;
constexpr auto monitorGap = 50ms, sampleWait = 5ms, holdMargin = 5ms;
constexpr double unloadedEncoderTolerance = 10, loadedEncoderTolerance = 25;
constexpr unsigned long watchReadCapacity = 300000;
constexpr double gfPerSdk = .029752137374591762, gfOffset = .011157704797483348, nPerGf = .00980665;

const std::array<TWatchVar, 6> watchChannels{{
    {WATCH_VAR_PRF_LOOP, 1, 1}, {WATCH_VAR_ENC_POS, axis, 1}, {WATCH_VAR_ATL_TORQUE, axis, 1},
    {WATCH_VAR_PRF_POS, axis, 1}, {WATCH_VAR_PRF_VEL, axis, 1}, {WATCH_VAR_AI, adcChannel, 1},
}};
constexpr char watchHeader[] = "frame,card_tick_sdk,encoder_position_raw,current_feedback_raw,"
                              "planner_position_watch,planner_velocity_watch,ai_sdk";
using Columns = std::array<std::vector<double>, watchChannels.size()>;

struct Condition {
    const char* id;
    const char* group;
    const char* mode;
    double forceN;
    long stage1, target;
    double speed, acc;
    int pvtMs, holdMs;
};

constexpr std::array<Condition, 16> conditions{{
    {"V0_v6", "V0", "TRAP", 0, 16000, 16000, 6, 180, 0, 2000},
    {"V0_v12", "V0", "TRAP", 0, 16000, 16000, 12, 250, 0, 2000},
    {"V1_0p2N_v6", "V1", "TRAP", 0.2, 16730, 16730, 6, 180, 0, 2500},
    {"V1_1p0N_v6", "V1", "TRAP", 1, 17179, 17179, 6, 180, 0, 2500},
    {"V1_1p5N_v6", "V1", "TRAP", 1.5, 17494, 17494, 6, 180, 0, 2500},
    {"V1_2p5N_v6", "V1", "TRAP", 2.5, 18032, 18032, 6, 180, 0, 2500},
    {"V1_3p0N_v6", "V1", "TRAP", 3, 18266, 18266, 6, 180, 0, 2500},
    {"V1_0p2N_v12", "V1", "TRAP", 0.2, 16730, 16730, 12, 250, 0, 2500},
    {"V1_1p0N_v12", "V1", "TRAP", 1, 17179, 17179, 12, 250, 0, 2500},
    {"V1_1p5N_v12", "V1", "TRAP", 1.5, 17494, 17494, 12, 250, 0, 2500},
    {"V1_2p5N_v12", "V1", "TRAP", 2.5, 18032, 18032, 12, 250, 0, 2500},
    {"V1_3p0N_v12", "V1", "TRAP", 3, 18266, 18266, 12, 250, 0, 2500},
    {"V2_1p5N_pvt", "V2", "SEG_PVT", 1.5, 16000, 17494, 10, 200, 350, 2500},
    {"V2_2p5N_pvt", "V2", "SEG_PVT", 2.5, 16000, 18032, 10, 200, 400, 2500},
    {"V2_3p0N_pvt", "V2", "SEG_PVT", 3, 16000, 18266, 10, 200, 400, 2500},
    {"V3_0p2_3p0N_pvt", "V3", "PRELOAD_PVT", 3, 16730, 18266, 6, 180, 400, 2500},
}};

struct Trial { int block; std::size_t condition; };
struct Knot { double t, x, v; };

constexpr std::uint32_t scheduleSeed(int session) {
    return static_cast<std::uint32_t>(20261206 + session);
}

std::vector<Trial> schedule(int session) {
    require(session == 1 || session == 2, "Invalid validation session");
    std::vector<Trial> plan{{session, 1}};
    for (std::size_t i = 0; i < conditions.size(); ++i) {
        if (i != 1) plan.push_back({session, i});
    }
    // Fixed unsigned 32-bit generator keeps Fisher-Yates identical in the offline evaluator.
    auto state = scheduleSeed(session);
    for (auto n = plan.size(); n > 2; --n) {
        state = state * 1664525u + 1013904223u;
        std::swap(plan[n - 1], plan[1 + state % (n - 1)]);
    }
    return plan;
}

bool safeId(const std::string& id) {
    return !id.empty() && id.find_first_not_of("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-")
           == std::string::npos;
}

std::string trialId(std::size_t n, const Condition& c) {
    std::ostringstream id;
    id << 'T' << std::setfill('0') << std::setw(2) << n << '_' << c.id;
    return id.str();
}

void validateSegment(const Knot& a, const Knot& b) {
    const double dt = b.t - a.t;
    require(dt > 0, "PVT knot times must increase");
    const double c = 3 * (b.x - a.x) / dt - (2 * a.v + b.v);
    const double d = 2 * (a.x - b.x) / dt + (a.v + b.v);
    const auto test = [&](double u) {
        const double speed = a.v + 2 * c * u + 3 * d * u * u;
        require(speed >= -1e-7 && speed <= 20 + 1e-7, "PVT Hermite speed out of domain");
    };
    test(0); test(1);
    if (d != 0) {
        const auto u = -c / (3 * d);
        if (u > 0 && u < 1) test(u);
    }
    require(std::max(std::abs(2 * c), std::abs(2 * c + 6 * d)) / dt <= .401, "PVT Hermite acceleration exceeds .401");
}

std::array<Knot, 21> knots(double from, long to, int ms) {
    require(ms > 0 && from >= contactRiskPulse - 1 && from < to && to <= maxPositionPulse, "Invalid PVT endpoints");
    std::array<Knot, 21> result{};
    const auto distance = to - from;
    for (std::size_t i = 0; i < result.size(); ++i) {
        const auto u = static_cast<double>(i) / (result.size() - 1);
        const auto u2 = u * u;
        result[i] = {ms * u, from + distance * u2 * u * (10 + u * (-15 + 6 * u)),
                     distance / ms * 30 * u2 * (1 - u) * (1 - u)};
    }
    result.front() = {0, from, 0};
    result.back() = {double(ms), double(to), 0};
    for (std::size_t i = 1; i < result.size(); ++i) validateSegment(result[i - 1], result[i]);
    return result;
}

struct Protection {
    int force = 0, current = 0;
    const char* failure(double x, double px, double volts, int raw) {
        if (!std::isfinite(x) || !std::isfinite(px) || x < 0 || px < 0 || x > maxPositionPulse || px > maxPositionPulse)
            return "position_hard_limit";
        if (!std::isfinite(volts) || std::abs(volts) >= saturationV) return "ADC_saturation_or_invalid";
        force = volts >= hardAdcV ? force + 1 : 0;
        current = std::abs(raw) >= currentAbortRaw ? current + 1 : 0;
        if (force >= 2) return "force_hard_limit";
        if (current >= 2) return "current_hard_limit";
        return nullptr;
    }
};

double clearance(double smooth, double following) {
    require(std::isfinite(smooth) && smooth > 0, "Invalid smooth stop deceleration");
    const auto speed = maxSpeed + speedMargin;
    return following + 10 + speed * monitorGap.count() + speed * speed / (2 * smooth);
}

void validatePlan(const Condition& c) {
    require(safeId(c.id) && parkPulse >= 10000 && c.stage1 > parkPulse && c.target >= c.stage1
            && c.target <= 18266 && c.speed >= 2 && c.speed <= maxSpeed && c.acc >= 50 && c.acc <= 600
            && c.holdMs >= 2000, "Invalid condition");
    const auto cruise = mm(c.stage1 - parkPulse) / c.speed - c.speed / c.acc;
    require(cruise >= .030, "Missing empty approach cruise");
    if (c.pvtMs) {
        knots(c.stage1, c.target, c.pvtMs);
        const auto duration = c.pvtMs / 1000.;
        const auto average = mm(c.target - c.stage1) / duration;
        const auto peak = 1.875 * average;
        const auto peakAcc = 10 / std::sqrt(3.) * mm(c.target - c.stage1) / (duration * duration);
        require(average >= 2 && peak <= maxSpeed && peakAcc >= 50 && peakAcc <= 600, "PVT summary out of V2 trajectory domain");
    }
}

void printPlan(std::ostream& out) {
    out << protocol << " 硬弹簧带载动态采集，6 通道 Watch，50 us，300000 帧。\n"
           "停泊 10500 pulse，接触风险线 16000 pulse，退回 5 mm/s、100 mm/s²。\n"
           "保护 18450 pulse / AI 3.70 V / 电流预警 1333 raw、停轴 1500 raw / 跟随 500 pulse / 50 ms。\n";
    out << "速度上限 " << maxSpeed << " mm/s，监控余量 " << speedMargin << " mm/s。\n";
    for (const int session : {1, 2}) {
        out << 'S' << session << " seed=" << scheduleSeed(session) << '\n';
        std::size_t index = 0;
        for (const auto& entry : schedule(session)) {
            const auto& c = conditions[entry.condition];
            validatePlan(c);
            out << 'S' << entry.block << ' ' << trialId(++index, c) << ' ' << parkPulse << " → "
                << c.stage1 << " → " << c.target << " pulse，" << c.speed << " mm/s，" << c.acc << " mm/s²，"
                << c.forceN << " N，hold " << c.holdMs << " ms，V2 计划域通过";
            if (c.pvtMs) {
                const auto k = knots(c.stage1, c.target, c.pvtMs);
                const auto duration = c.pvtMs / 1000.;
                const auto distance = mm(c.target - c.stage1);
                out << "，PVT 21 节点 " << k.front().t << "～" << k.back().t << " ms，步长 " << k[1].t
                    << " ms，均速/峰速 " << distance / duration << '/' << 1.875 * distance / duration
                    << " mm/s，峰加 " << 10 / std::sqrt(3.) * distance / (duration * duration)
                    << " mm/s²，Hermite 通过";
            }
            out << '\n';
        }
    }
}

double endpointEncoderTolerance(double target) {
    return target > contactRiskPulse ? loadedEncoderTolerance : unloadedEncoderTolerance;
}

bool stationary(const State& s, double target, double encoderTolerance, double plannerTolerance) {
    return !(s.status & movingMask) && std::abs(s.planV) <= velocityTol &&
           std::abs(s.x - target) <= encoderTolerance && std::abs(s.planX - target) <= plannerTolerance;
}

void selfTest() {
    for (const auto& c : conditions) validatePlan(c);
    const auto one = schedule(1), two = schedule(2);
    require(one.size() == 16 && two.size() == 16 && holdMargin == 5ms && maxSpeed == 12.50,
            "Schedule length, speed cap or hold margin regression");
    for (const auto session : {1, 2}) {
        const auto plan = schedule(session);
        const auto repeated = schedule(session);
        std::array<bool, 16> seen{};
        require(plan.front().condition == 1, "Session baseline is not first");
        for (std::size_t i = 0; i < plan.size(); ++i) {
            require(plan[i].block == session && plan[i].condition == repeated[i].condition
                    && !seen[plan[i].condition], "Missing, duplicate or non-deterministic condition");
            seen[plan[i].condition] = true;
        }
    }
    require(!std::equal(one.begin(), one.end(), two.begin(), [](const Trial& a, const Trial& b) {
        return a.condition == b.condition;
    }), "Session orders identical");
    const auto reserve = clearance(.995, followMax);
    require(reserve >= 1220 && reserve <= 1225 && parkPulse - reserve >= 0
            && maxPositionPulse + reserve <= 25000, "Stopping reserve regression");
    const auto k = knots(16730.25, 18266, 400);
    require(k.front().x == 16730.25 && k.back().x == 18266 && k[1].t == 20, "Absolute PVT knot mismatch");
    require(knots(16000, 17494, 350)[1].t == 17.5, "350 ms PVT time grid mismatch");
    bool caught = false;
    try { validateSegment({0, 16000, 0}, {1, 16642, 0}); } catch (const std::runtime_error&) { caught = true; }
    require(caught, "Invalid Hermite segment passed");
    Protection p;
    require(!p.failure(18000, 18000, 3.7, 0) && p.failure(18000, 18000, 3.71, 0), "Force threshold test failed");
    p = {};
    require(!p.failure(18000, 18000, 0, -1500) && p.failure(18000, 18000, 0, 1500), "Current threshold test failed");
    require(p.failure(18451, 18000, 0, 0) && p.failure(18000, 18451, 0, 0)
            && p.failure(18000, 18000, -9.9, 0), "Instant protection test failed");
    require(endpointEncoderTolerance(parkPulse) == 10 && endpointEncoderTolerance(contactRiskPulse) == 10
            && endpointEncoderTolerance(16730) == 25 && endpointEncoderTolerance(18266) == 25,
            "Endpoint tolerance classification failed");
    State endpointSample{};
    endpointSample.x = 18255;
    endpointSample.planX = 18266;
    require(stationary(endpointSample, 18266, loadedEncoderTolerance, 2)
            && !stationary(endpointSample, 18266, unloadedEncoderTolerance, 2), "11-pulse loaded endpoint regression");
    endpointSample.x = 18241;
    require(stationary(endpointSample, 18266, loadedEncoderTolerance, 2), "25-pulse loaded boundary rejected");
    endpointSample.x -= 1;
    require(!stationary(endpointSample, 18266, loadedEncoderTolerance, 2), "Loaded encoder tolerance exceeded");
    endpointSample.x = 18266;
    endpointSample.planX += 3;
    require(!stationary(endpointSample, 18266, loadedEncoderTolerance, 2), "Planner tolerance changed");
    std::cout << "Endpoint tolerances 10/25 pulse and independent planner tolerance passed.\n";
    const auto id = trialId(16, conditions.back());
    std::istringstream manifest("protocol=Z-P4-3-VAL-01\ntrial_id=" + id + "\n");
    std::map<std::string, std::string> fields;
    for (std::string line; std::getline(manifest, line);) {
        const auto at = line.find('=');
        fields.emplace(line.substr(0, at), line.substr(at + 1));
    }
    require(safeId(id) && !safeId("../file") && fields.at("protocol") == protocol && fields.at("trial_id") == id,
            "Trial filename or manifest parser test failed");
    std::cout << "P4-3 offline self-test passed: S1/S2 16+16, V2 plan domain, 21-knot Hermite, 12.50 mm/s, stopping reserve, protection and trial IDs. No SDK calls.\n";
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


struct Supervisor {
    Supervisor(Axis& motor, std::ostream& monitor) : motor(motor), trace(monitor), origin(Clock::now()) {}
    Axis& motor;
    std::ostream& trace;
    Clock::time_point origin, previousMonitor{};
    Protection guard;
    double follow = followMax, cap = transferSpeed, maximumFollow = 0;
    std::size_t trial = 0;
    std::string phase = "setup";
    bool pvt = false, warning = false, sessionWarning = false, unsafe = false;
    double volts = 0, lastEncoder = 0, lastPlanner = 0;
    short lastCurrent = 0;

    State read() {
        try {
            require(!stopRequested(), "operator_stop");
            const auto now = Clock::now();
            require(previousMonitor == Clock::time_point{} || now - previousMonitor <= monitorGap, "monitor_gap_exceeded_50_ms");
            previousMonitor = now;
            const auto s = motor.feedback();
            lastEncoder = s.x;
            lastPlanner = s.planX;
            require((s.status & enableMask) && !(s.status & faultMask) && !s.plus && !s.minus && s.mode == 2 &&
                    s.planner == (pvt ? PROFILE_MODE_PVT : PROFILE_MODE_TRAP), "unexpected axis status or mode");
            require(std::isfinite(s.v) && std::isfinite(s.planV) && std::isfinite(s.error), "invalid axis feedback");
            const auto a = readAdc();
            volts = a.volts;
            short current = 0;
            const auto currentRc = GTN_GetAtlTorque(core, axis, &current);
            lastCurrent = current;
            require(a.rc == 0 && currentRc == 0, "failed AI/current read");
            const char* failure = guard.failure(s.x, s.planX, volts, current);
            maximumFollow = std::max({maximumFollow, std::abs(s.error), std::abs(s.x - s.planX)});
            warning |= std::abs(int(current)) >= currentWarnRaw;
            sessionWarning |= warning;
            require(!failure, failure ? failure : "");
            require(std::abs(s.error) < follow && std::abs(s.x - s.planX) < follow, "following_error_hard_limit");
            require(std::abs(s.planV) <= cap + speedMargin, "planner_speed_limit");
            trace << elapsedUs(origin) << ',' << trial << ',' << phase << ',' << s.x << ',' << s.planX << ','
                  << s.planV << ',' << s.error << ',' << current << ',' << volts << ',' << s.status << '\n';
            return s;
        } catch (...) {
            unsafe = true;
            throw;
        }
    }
};

State waitReady(Supervisor& guard, double at, double encoderTolerance, double plannerTolerance, double timeout = 1.8) {
    const auto end = Clock::now() + std::chrono::duration<double>(timeout);
    TailWindow stable;
    while (Clock::now() < end) {
        const auto s = guard.read();
        if (stationary(s, at, encoderTolerance, plannerTolerance)) {
            if (stable.extend(Axis::hostUs(Clock::now()), s.x)) return s;
        } else stable = {};
        std::this_thread::sleep_for(sampleWait);
    }
    throw std::runtime_error("stationary_window_timeout");
}

using Mark = std::function<void(const std::string&)>;

void timedHold(Supervisor& guard, long at, int ms, const std::string& phase, const Mark& mark = {}) {
    guard.phase = phase;
    if (mark) mark(phase + "_begin");
    const auto end = Clock::now() + std::chrono::milliseconds(ms) + holdMargin;
    while (true) {
        require(stationary(guard.read(), at, endpointEncoderTolerance(at), 10), "position or planner changed during hold");
        const auto now = Clock::now();
        if (now >= end) break;
        std::this_thread::sleep_until(std::min(end, now + sampleWait));
    }
    if (mark) mark(phase + "_end");
}

void trap(Axis& motor, Recorder& card, Supervisor& guard, std::ostream& log, long from, long to,
          double speed, double acc, const std::string& phase, const Mark& mark = {}) {
    guard.phase = phase;
    guard.cap = speed;
    waitReady(guard, from, endpointEncoderTolerance(from), 10);
    motor.setTrap(to, speed, acc, log, phase.c_str(), corePeriod);
    const auto ready = guard.read();
    require(stationary(ready, from, endpointEncoderTolerance(from), 10), "TRAP start not confirmed");
    if (mark) mark(phase + "_before");
    require(!stopRequested(), "operator_stop");
    card.check("GTN_Update", GTN_Update(core, axisMask));
    if (mark) mark(phase + "_after");
    const auto end = Clock::now() + std::chrono::duration<double>(std::abs(mm(to - from)) / speed + 3);
    int settled = 0;
    while (Clock::now() < end) {
        const auto s = guard.read();
        settled = stationary(s, to, endpointEncoderTolerance(to), 10) ? settled + 1 : 0;
        if (settled >= 3) { if (mark) mark(phase + "_settled"); return; }
        std::this_thread::sleep_for(sampleWait);
    }
    throw std::runtime_error("TRAP arrival timeout");
}

using Nodes = std::array<Knot, 21>;

void pvt(Recorder& card, Supervisor& guard, const Condition& c, const Mark& mark, Nodes& sent, bool& haveNodes) {
    guard.phase = "stage2";
    guard.cap = maxSpeed;
    const auto initial = waitReady(guard, c.stage1, endpointEncoderTolerance(c.stage1), 1);
    sent = knots(initial.planX, c.target, c.pvtMs);
    require(!stopRequested(), "operator_stop");
    card.check("GTN_PrfPvt", GTN_PrfPvt(core, axis));
    guard.pvt = true;
    std::array<double, 21> time{}, position{}, velocity{};
    for (std::size_t i = 0; i < sent.size(); ++i) {
        time[i] = sent[i].t; position[i] = sent[i].x; velocity[i] = sent[i].v;
    }
    card.check("GTN_PvtTable", GTN_PvtTable(core, pvtTable, static_cast<long>(time.size()),
                                          time.data(), position.data(), velocity.data()));
    haveNodes = true;
    card.check("GTN_PvtTableSelect", GTN_PvtTableSelect(core, axis, pvtTable));
    card.check("GTN_SetPvtLoop", GTN_SetPvtLoop(core, axis, 1));
    long count = 0, loop = 0;
    card.check("GTN_GetPvtLoop", GTN_GetPvtLoop(core, axis, &count, &loop));
    require(loop == 1, "PVT loop readback mismatch");
    const auto ready = waitReady(guard, c.stage1, endpointEncoderTolerance(c.stage1), 1);
    require(std::abs(ready.planX - sent.front().x) <= 1e-7, "PVT first node no longer matches planner");
    require(!stopRequested(), "operator_stop");
    mark("stage2_before");
    card.check("GTN_PvtStart", GTN_PvtStart(core, axisMask));
    mark("stage2_after");
    const auto end = Clock::now() + std::chrono::milliseconds(c.pvtMs + 2200);
    bool progressed = false;
    int settled = 0;
    while (Clock::now() < end) {
        const auto s = guard.read();
        short table = 0;
        double elapsed = 0;
        card.check("GTN_PvtStatus", GTN_PvtStatus(core, axis, &table, &elapsed));
        require(table == pvtTable && std::isfinite(elapsed), "PVT table or clock invalid");
        progressed |= std::abs(s.planX - sent.front().x) > 10;
        settled = progressed && stationary(s, c.target, endpointEncoderTolerance(c.target), 10) ? settled + 1 : 0;
        if (settled >= 3) { mark("stage2_settled"); return; }
        std::this_thread::sleep_for(sampleWait);
    }
    throw std::runtime_error("PVT completion timeout");
}

void restoreTrap(Recorder& card, Supervisor& guard) {
    card.check("GTN_PrfTrap", GTN_PrfTrap(core, axis));
    guard.pvt = false;
    guard.read();
}

struct Event { std::string name; CardClock clock; long long host; };

void digest(std::ostream& log, const fs::path& root, const fs::path& path) {
    log << "sha256." << path.lexically_relative(root).generic_u8string() << '=' << sha256(path) << '\n';
}

bool stopAndRecover(Recorder& card, Supervisor& guard, std::ostream& log, double reserve) noexcept {
    const auto stopRc = GTN_Stop(core, axisMask, 0);
    try {
        log << "abnormal_stop_rc=" << stopRc << '\n';
        State s{};
        TailWindow stable;
        bool stopped = false;
        const auto deadline = Clock::now() + 2s;
        while (Clock::now() < deadline) {
            s = guard.motor.feedback();
            if (!(s.status & movingMask) && std::abs(s.planV) <= velocityTol &&
                std::isfinite(s.x) && stable.extend(Axis::hostUs(Clock::now()), s.x)) {
                stopped = true;
                break;
            }
            if ((s.status & movingMask) || std::abs(s.planV) > velocityTol) stable = {};
            std::this_thread::sleep_for(sampleWait);
        }
        require(stopRc == 0 && stopped, "Emergency stop not confirmed");
        guard.previousMonitor = {};
        if (s.planner == PROFILE_MODE_PVT || guard.pvt) {
            card.check("GTN_PrfTrap.abnormal", GTN_PrfTrap(core, axis));
            guard.pvt = false;
            s = guard.motor.feedback();
            require(s.planner == PROFILE_MODE_TRAP, "TRAP restoration not confirmed");
        }
        if (guard.unsafe || stopRequested() || reserve <= 0) {
            log << "abnormal_return=requires_site_confirmation\n";
            return false;
        }
        guard.cap = returnSpeed;
        s = guard.read();
        require(std::abs(guard.volts) < hardAdcV && guard.guard.current == 0 && guard.guard.force == 0 &&
                std::min(s.x, double(parkPulse)) >= reserve && std::max(s.x, double(parkPulse)) + reserve <= 25000,
                "Recovery path or protection readings unconfirmed");
        if (!stationary(s, parkPulse, unloadedEncoderTolerance, 10))
            trap(guard.motor, card, guard, log, std::lround(s.x), parkPulse, returnSpeed, returnAcc, "recovery");
        waitReady(guard, parkPulse, unloadedEncoderTolerance, 10);
        log << "abnormal_return=park_confirmed\n";
        return true;
    } catch (const std::exception& error) {
        try { log << "abnormal_recovery_error=" << error.what() << '\n'; } catch (...) {}
        GTN_Stop(core, axisMask, 0);
        return false;
    }
}

struct TrialSummary {
    std::size_t frames = 0, gaps = 0;
    double peakGf = 0, holdGf = 0, peakRaw = 0, drift = 0;
    bool complete = false;
};

double medianAt(const Columns& cols, Tick end) {
    const auto index = end - decodeTick(cols.front().front());
    constexpr Tick count = 4000;  // Last 200 ms of the requested hold.
    require(index >= count && index < cols[5].size(), "Hold tail missing from Watch");
    std::vector<double> values(cols[5].begin() + (index - count), cols[5].begin() + index);
    std::sort(values.begin(), values.end());
    return (values[count / 2] + values[count / 2 - 1]) / 2;
}

TrialSummary capture(const fs::path& root, const fs::path& folder, const std::string& id, const Condition& c,
                     Recorder& card, Supervisor& guard, std::ostream& log, double reserve) {
    const auto watchPath = folder / (id + ".watch.csv");
    const auto batchPath = folder / (id + ".batches.csv");
    const auto eventPath = folder / (id + ".events.csv");
    auto watch = createFile(watchPath);
    auto batches = createFile(batchPath);
    auto events = createFile(eventPath);
    watch << watchHeader << '\n';
    batches << "column,channel_code,host_read_begin_us,host_read_end_us,frames,rc,overflow\n";
    events << "event,card_clock_ms,card_tick,host_us,pvt_node,time_ms,pos_abs_pulse,vel_pulse_ms\n";
    guard.previousMonitor = {};
    std::vector<Event> timeline;
    Nodes sent{};
    bool haveNodes = false;
    const Mark mark = [&](const std::string& name) {
        CardClock clock{};
        card.check("GTN_GetClockHighPrecision." + name, GTN_GetClockHighPrecision(core, &clock.tick));
        card.check("GTN_GetClock." + name, GTN_GetClock(core, &clock.ms));
        timeline.push_back({name, clock, elapsedUs(guard.origin)});
    };
    const auto writeEvents = [&] {
        for (const auto& e : timeline)
            events << e.name << ',' << e.clock.ms << ',' << e.clock.tick << ',' << e.host << ",,,,\n";
        if (haveNodes) {
            for (std::size_t i = 0; i < sent.size(); ++i)
                events << "pvt_node,,,," << i << ',' << sent[i].t << ',' << sent[i].x << ',' << sent[i].v << '\n';
        }
        events.close();
    };
    TrialSummary result;
    bool watchActive = false;
    const auto freeze = [&](bool accept) {
        card.stop();
        watchActive = false;
        if (accept) mark("watch_after");
        const auto stopped = card.info(id + ".stopped");
        auto data = readColumns(log, batches, guard.origin, watchReadCapacity, watchChannels);
        saveWatchRows(watch, data.columns);
        watch.close();
        batches.close();
        result.frames = data.columns.front().size();
        if (!accept) return;
        const auto after = card.info(id + ".after_read");
        require(data.aligned && !stopped.run && !after.run && stopped.varCount == watchChannels.size()
                && after.varCount == stopped.varCount && after.time == stopped.time && after.head == stopped.head
                && stopped.time == result.frames, "Watch batch state mismatch");
        result.gaps = countDiscontinuities(data.columns, timeline.front().clock.tick, timeline.back().clock.tick);
        require(!result.gaps, "Watch discontinuity");
        const auto first = decodeTick(data.columns[0].front());
        Tick latest = 0;
        for (std::size_t i = 1; i + 1 < timeline.size(); ++i) {
            const auto index = timeline[i].clock.tick - first;
            require(index >= latest && index < result.frames, "Event missing from Watch");
            latest = index;
        }
        const auto tickAt = [&](const char* name) {
            const auto it = std::find_if(timeline.begin(), timeline.end(), [&](const Event& e) { return e.name == name; });
            require(it != timeline.end(), "Missing hold event");
            return it->clock.tick;
        };
        const auto& ai = data.columns[5];
        result.peakGf = *std::max_element(ai.begin(), ai.end()) * gfPerSdk + gfOffset;
        result.holdGf = medianAt(data.columns, tickAt("hold_end")) * gfPerSdk + gfOffset;
        result.drift = (medianAt(data.columns, tickAt("post_hold_end")) - medianAt(data.columns, tickAt("pre_hold_end"))) * gfPerSdk;
        for (const auto raw : data.columns[2]) result.peakRaw = std::max(result.peakRaw, std::abs(raw));
        guard.warning |= result.peakRaw >= currentWarnRaw;
        guard.sessionWarning |= guard.warning;
    };

    try {
        guard.phase = "watch_setup";
        guard.cap = transferSpeed;
        waitReady(guard, parkPulse, unloadedEncoderTolerance, 10);
        require(std::abs(guard.volts) <= .20, "unloaded_AI_gate");
        card.configure(watchChannels);
        guard.previousMonitor = {};
        guard.read();
        mark("watch_before");
        watchActive = true;
        card.start();
        auto running = card.info(id + ".started");
        require(running.run && running.varCount == watchChannels.size() && running.interval == interval &&
                running.mode == WATCH_MODE_STATIC && running.threshold >= watchReadCapacity,
                "Watch configuration or configured capacity mismatch");
        if (!running.time) {
            std::this_thread::sleep_for(sampleWait);
            guard.read();
            running = card.info(id + ".first_frame");
            require(running.run && running.time > 0, "Watch first frame missing");
        }
        timedHold(guard, parkPulse, 500, "pre_hold", mark);
        require(std::abs(guard.volts) <= .20, "unloaded_AI_gate_before_press");
        trap(guard.motor, card, guard, log, parkPulse, c.stage1, c.speed, c.acc, "stage1", mark);
        if (c.pvtMs) {
            timedHold(guard, c.stage1, 500, "mid_pause", mark);
            pvt(card, guard, c, mark, sent, haveNodes);
        }
        timedHold(guard, c.target, c.holdMs, "hold", mark);
        if (c.pvtMs) {
            waitReady(guard, c.target, endpointEncoderTolerance(c.target), 2);
            restoreTrap(card, guard);
            waitReady(guard, c.target, endpointEncoderTolerance(c.target), 2);
            mark("trap_restored");
        }
        trap(guard.motor, card, guard, log, c.target, parkPulse, returnSpeed, returnAcc, "return", mark);
        timedHold(guard, parkPulse, 500, "post_hold", mark);
        std::this_thread::sleep_for(sampleWait);
        guard.read();
        freeze(true);
        writeEvents();
        for (const auto& path : {watchPath, batchPath, eventPath}) digest(log, root, path);
        guard.previousMonitor = {};
        timedHold(guard, parkPulse, 500, "between_trials");
        result.complete = true;
    } catch (const std::exception& e) {
        // Stop immediately. Preserve the captured Watch record before deciding
        // whether any additional motion can be issued.
        const auto rc = GTN_Stop(core, axisMask, 0);
        log << id << ".error=" << e.what() << '\n' << id << ".stop_rc=" << rc
            << '\n' << id << ".last_sample=" << guard.phase << ',' << guard.lastEncoder << ','
            << guard.lastPlanner << ',' << guard.lastCurrent << ',' << guard.volts << '\n';
        if (watchActive) {
            try { freeze(false); } catch (const std::exception& partial) { log << "partial_watch_error=" << partial.what() << '\n'; }
        }
        if (events.is_open()) writeEvents();
        if (watch.is_open()) watch.close();
        if (batches.is_open()) batches.close();
        if (rc != 0) guard.unsafe = true;
        stopAndRecover(card, guard, log, reserve);
        for (const auto& path : {watchPath, batchPath, eventPath}) digest(log, root, path);
        if (!result.frames || !fs::exists(watchPath)) log << id << ".partial_capture=unavailable\n";
        log << id << ".partial_files=" << watchPath.filename().string() << ',' << eventPath.filename().string() << '\n';
        std::cerr << id << ' ' << e.what() << '\n';
    }
    return result;
}

int runSession(int session) {
    const auto root = projectRoot(L"ZRForceAcquisition.vcxproj");
    const auto id = sessionId(session == 1 ? "Z-P4-3-VAL-S1_" : "Z-P4-3-VAL-S2_");
    const auto raw = root / "data/raw", folder = raw / id;
    const auto monitorPath = raw / (id + ".monitor.csv");
    const auto trialsPath = raw / (id + ".trials.csv");
    auto log = createFile(root / "manifest" / (id + ".txt"));
    auto trace = createFile(monitorPath);
    auto trials = createFile(trialsPath);
    fs::create_directories(folder);
    trace << "host_us,trial_index,phase,enc_pos,plan_pos,plan_vel,follow_err,atl_torque_raw,adc_v,status\n";
    trials << "trial_index,block,trial_id,group,mode,target_force_n,stage1_pulse,target_pulse,speed_mm_s,acc_mm_s2,"
              "pvt_duration_ms,hold_ms,watch_frames,watch_discontinuities,peak_force_gf_unaligned,peak_abs_current_raw,"
              "current_warn_hit,max_abs_follow_err_pulse,return_zero_drift_gf,outcome,watch_file,events_file\n";
    log << "protocol=" << protocol << "\nsession_id=" << id << "\nrun_mode=val_s" << session
        << "\nvalidation_session=S" << session << "\nschedule_seed=" << scheduleSeed(session)
        << "\nmax_speed_mm_s=" << maxSpeed
        << "\nbuild=" << __DATE__ << ' ' << __TIME__ << "\ncore=" << core << "\naxis=" << axis
        << "\naxis_startup_evidence=not_verified\npark_pulse=" << parkPulse << "\ncontact_risk_pulse=" << contactRiskPulse
        << "\nmax_position_pulse=" << maxPositionPulse << "\nhard_safety_adc_v=" << hardAdcV
        << "\ncurrent_warn_raw=" << currentWarnRaw << "\ncurrent_abort_raw=" << currentAbortRaw
        << "\nmonitor_gap_ms=" << monitorGap.count() << "\nwatch_read_capacity=" << watchReadCapacity
        << "\nreturn_speed_mm_s=" << returnSpeed << "\nreturn_acc_mm_s2=" << returnAcc << '\n';
    Recorder card(log);
    Axis motor(card, log);
    Supervisor guard(motor, trace);
    double reserve = 0;
    bool owned = false, complete = false;
    try {
        require(!stopRequested(), "operator_stop");
        card.connect();
        require(verifyCorePeriod(card, log) == corePeriod, "Core period differs from 50 us");
        double filter = 0;
        card.check("GTN_GetAdcFilterPrm", GTN_GetAdcFilterPrm(core, adcChannel, &filter));
        require(std::isfinite(filter), "Invalid AI filter");
        log << "adc_filter_coefficient=" << filter << '\n';
        long following = 0;
        card.check("GTN_GetAxisPosErrLimit", GTN_GetAxisPosErrLimit(core, axis, &following));
        require(following >= 0, "Invalid following limit");
        guard.follow = following > 0 ? std::min(followMax, double(following)) : followMax;
        double smooth = 0, abrupt = 0;
        card.check("GTN_GetStopDec", GTN_GetStopDec(core, axis, &smooth, &abrupt));
        require(std::isfinite(abrupt) && abrupt > 0, "Invalid abrupt stop deceleration");
        reserve = clearance(smooth, guard.follow);
        auto initial = guard.read();
        initial = waitReady(guard, std::lround(initial.x), unloadedEncoderTolerance, 10);
        require(std::min(initial.x, double(parkPulse)) >= reserve &&
                std::max(initial.x, double(maxPositionPulse)) + reserve <= 25000, "Insufficient parking clearance");
        log << "initial.encoder_pulse=" << initial.x << "\ninitial.planner_pulse=" << initial.planX
            << "\ninitial.status=" << initial.status << "\ninitial.adc_v=" << guard.volts
            << "\nfollow_limit_pulse=" << guard.follow << "\nsmooth_stop_dec_pulse_ms2=" << smooth
            << "\nstopping_reserve_pulse=" << reserve << '\n';
        const auto timer = card.info("preflight_timer");
        const auto background = card.info("preflight_background", WATCH_GROUP_BACKGROUND);
        require(!timer.run && !timer.enable && !background.run && !background.enable, "Watch group busy");
        owned = true;
        int priorDirection = 0;
        if (!stationary(initial, parkPulse, unloadedEncoderTolerance, 10)) {
            priorDirection = initial.x > parkPulse ? -1 : 1;
            trap(motor, card, guard, log, std::lround(initial.x), parkPulse, transferSpeed, transferAcc, "transfer");
        }
        waitReady(guard, parkPulse, unloadedEncoderTolerance, 10);
        require(std::abs(guard.volts) <= .20, "unloaded_AI_gate");
        log << "first_trial_preceding_direction=" << priorDirection << "\npark_unloaded_v=" << guard.volts << '\n';

        complete = true;
        for (const auto& entry : schedule(session)) {
            ++guard.trial;
            guard.warning = false;
            guard.maximumFollow = 0;
            const auto& c = conditions[entry.condition];
            const auto key = trialId(guard.trial, c);
            const auto result = capture(root, folder, key, c, card, guard, log, reserve);
            trials << guard.trial << ',' << entry.block << ',' << key << ',' << c.group << ',' << c.mode << ',' << c.forceN
                   << ',' << c.stage1 << ',' << c.target << ',' << c.speed << ',' << c.acc << ',' << c.pvtMs << ','
                   << c.holdMs << ',' << result.frames << ',' << result.gaps << ',' << result.peakGf << ',' << result.peakRaw
                   << ',' << guard.warning << ',' << guard.maximumFollow << ',' << result.drift << ','
                   << (result.complete ? "complete" : "incomplete") << ',' << id << '/' << key << ".watch.csv,"
                   << id << '/' << key << ".events.csv\n" << std::flush;
            if (!result.complete) { complete = false; break; }
            std::cout << key << " 目标 " << c.forceN << " N，保持 " << result.holdGf << " gf / "
                      << result.holdGf * nPerGf << " N，峰值电流 " << result.peakRaw << " raw / "
                      << result.peakRaw * .0012 << " A，跟随偏差 " << guard.maximumFollow << " pulse，"
                      << result.frames << " 帧，断帧 " << result.gaps << (guard.warning ? "，电流预警" : "") << '\n';
        }
    } catch (const std::exception& e) {
        if (owned) stopAndRecover(card, guard, log, reserve);
        log << "error=" << e.what() << '\n';
        std::cerr << e.what() << '\n';
        complete = false;
    }
    card.cleanup();
    complete &= card.cleanupOk;
    try {
        trace.close();
        trials.close();
        digest(log, root, monitorPath);
        digest(log, root, trialsPath);
    } catch (const std::exception& e) {
        log << "archive_error=" << e.what() << '\n';
        complete = false;
    }
    log << "current_warn_hit=" << guard.sessionWarning << "\noutcome=" << (complete ? "complete" : "incomplete")
        << '\n' << std::flush;
    std::cout << id << (complete ? " 完成。" : " 未完成。") << (guard.sessionWarning ? "触及电流预警线。\n" : "\n");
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
        const std::string command = argc == 2 ? argv[1] : "";
        if (command == "--plan") { printPlan(std::cout); return 0; }
        if (command == "--self-test") { selfTest(); return 0; }
        require(interactive, "Use --plan, --self-test or the interactive menu");
        std::cout << protocol << " 硬弹簧带载动态采集，六通道 50 us Watch。\n"
                     "停泊 10500 pulse，最高目标 18266 pulse，12 mm/s 高速档，五次 PVT 21 节点。\n"
                     "保护 18450 pulse、AI 3.70 V、电流 1333 raw 预警 / 1500 raw 停轴，跟随 500 pulse，50 ms 看门狗。\n"
                     "1 独立验收 S1（16 条） | 2 独立验收 S2（16 条，跨日） | 0 退出 > " << std::flush;
        std::string choice, confirmation;
        if (!readLine(choice) || (choice != "1" && choice != "2")) {
            pauseIfInteractive();
            return 0;
        }
        std::cout << "核对硬弹簧、Z/R 轴、限位、急停、抱闸及本轮授权范围，输入 Y 开始 > " << std::flush;
        if (!readLine(confirmation) || (confirmation != "Y" && confirmation != "y")) {
            pauseIfInteractive();
            return 0;
        }
        require(SetConsoleCtrlHandler(onCtrl, TRUE), "Cannot install console cancellation handler");
        const auto code = runSession(choice == "1" ? 1 : 2);
        pauseIfInteractive();
        return code;
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        pauseIfInteractive();
        return 1;
    }
}

