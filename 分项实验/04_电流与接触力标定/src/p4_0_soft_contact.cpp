#include "matched_motion.hpp"

namespace {
using namespace matched_motion;

constexpr char protocol[] = "Z-P4-0-SOFT-01";
constexpr long contact = 15670, unloaded = 15580, loaded = 15970, siteUpper = 25000;
constexpr double pressSpeed = 0.5, pressAcceleration = 20.0, follow = 500.0;
constexpr auto monitorGap = 50ms;
constexpr auto sampleWait = 5ms;

const std::array<TWatchVar, 5> watchChannels{{
    {WATCH_VAR_PRF_LOOP, 1, 1}, {WATCH_VAR_ENC_POS, axis, 1},
    {WATCH_VAR_ENC_VEL, axis, 1}, {WATCH_VAR_ATL_TORQUE, axis, 1}, {WATCH_VAR_AI, 1, 1}
}};

template<class Move, class Hold>
void sequence(bool repeat, Move move, Hold hold) {
    if (!repeat) move("initial_retreat", contact, unloaded);
    hold("unloaded", unloaded, 1s);
    move("press", unloaded, loaded);
    hold("loaded", loaded, 2s);
    move("return", loaded, unloaded);
    hold("returned", unloaded, 1s);
}

double stoppingReservePulse(double smoothPulseMs2) {
    require(std::isfinite(smoothPulseMs2) && smoothPulseMs2 > 0, "Invalid smooth stop deceleration");
    const double velocity = pressSpeed * pulsePerMm / 1000;
    return follow + pulsePerMm * positionTol + velocity * monitorGap.count()
           + velocity * velocity / (2 * smoothPulseMs2);
}

void checkEnvelope(double actualPosition, double stopReserve) {
    const double low = std::min(actualPosition, double(unloaded));
    const double high = std::max(actualPosition, double(loaded));
    require(std::isfinite(stopReserve) && low - stopReserve >= 0 &&
            high + stopReserve <= siteUpper, "Stopping reserve exceeds confirmed site bounds");
}

void printPlan(std::ostream& out, bool repeat = false) {
    out << "protocol=" << protocol << "\n"
        << "contact_pulse=" << contact << "\npositive_position_limit_pulse=" << siteUpper
        << "\nspeed_mm_s=" << pressSpeed << "\ntrap_acceleration_mm_s2=" << pressAcceleration
        << "\nfollowing_error_limit_pulse=" << follow << '\n';
    sequence(repeat, [&](const char* phase, long from, long to) {
        out << phase << '=' << from << " -> " << to << " pulse\n";
    }, [&](const char* phase, long at, std::chrono::seconds duration) {
        out << phase << '=' << at << " pulse, " << duration.count() << " s\n";
    });
}

void selfTest() {
    std::ostringstream plan;
    printPlan(plan);
    require(plan.str().find("initial_retreat=15670 -> 15580") != std::string::npos &&
            plan.str().find("press=15580 -> 15970") != std::string::npos &&
            plan.str().find("return=15970 -> 15580") != std::string::npos, "Unexpected point table");
    std::ostringstream repeatPlan;
    printPlan(repeatPlan, true);
    require(repeatPlan.str().find("initial_retreat") == std::string::npos &&
            repeatPlan.str().find("unloaded=15580 pulse, 1 s") != std::string::npos &&
            repeatPlan.str().find("loaded=15970 pulse, 2 s") != std::string::npos &&
            repeatPlan.str().find("return=15970 -> 15580") != std::string::npos, "Unexpected repeat point table");
    const double reserve = stoppingReservePulse(.99);
    require(reserve > 535 && reserve < 536, "Unexpected stopping reserve");
    checkEnvelope(contact, reserve);
    bool rejected = false;
    try { checkEnvelope(0, reserve); } catch (const std::runtime_error&) { rejected = true; }
    require(rejected, "Zero-position transfer was unexpectedly accepted");
    rejected = false;
    try { checkEnvelope(contact, 10000); } catch (const std::runtime_error&) { rejected = true; }
    require(rejected, "Too little positive reserve was unexpectedly accepted");
    std::cout << "P4-0 soft contact offline tests passed. No SDK calls.\n";
}

double preflight(Recorder& card, Axis& motor, std::ostream& log, bool repeat) {
    motor.setFollowLimit(follow);
    const auto state = motor.read();
    log << "position_pulse=" << state.x << "\nplanned_pulse=" << state.planX
        << "\nvelocity_sdk=" << state.v << "\nmode=" << state.mode
        << "\nstatus=" << state.status << "\nfollowing_error_pulse=" << state.error << '\n';
    motor.readyAt(repeat ? unloaded : contact, nullptr, "");
    double smooth = 0, abrupt = 0;
    card.check("GTN_GetStopDec", GTN_GetStopDec(core, axis, &smooth, &abrupt));
    require(std::isfinite(abrupt) && abrupt > 0, "Invalid emergency stop deceleration");
    const auto reserve = stoppingReservePulse(smooth);
    checkEnvelope(state.x, reserve);
    log << "smooth_stop_dec_pulse_ms2=" << smooth << "\nabrupt_stop_dec_pulse_ms2=" << abrupt
        << "\nstop_reserve_pulse=" << reserve
        << "\npositive_envelope_pulse=" << std::max(state.x, double(loaded)) + reserve << '\n';
    return reserve;
}

int readOnly(bool repeat) {
    Recorder card(std::cout);
    Axis motor(card, std::cout);
    card.connect();
    printPlan(std::cout, repeat);
    preflight(card, motor, std::cout, repeat);
    card.info("timer");
    card.info("background", WATCH_GROUP_BACKGROUND);
    card.cleanup();
    return card.cleanupOk ? 0 : 1;
}

void saveWatch(std::ostream& raw, const WatchColumns<watchChannels.size()>& data) {
    raw << "frame,card_tick_sdk,encoder_position_raw,encoder_velocity_sdk,current_feedback_raw,ai_sdk\n";
    std::size_t rows = 0;
    for (const auto& column : data.columns) rows = std::max(rows, column.size());
    for (std::size_t i = 0; i < rows; ++i) {
        raw << i;
        for (const auto& column : data.columns) {
            raw << ',';
            if (i < column.size()) raw << column[i];
        }
        raw << '\n';
    }
    raw.flush();
}

int run(bool repeat) {
    const auto root = projectRoot(L"ZRForceAcquisition.vcxproj");
    const auto id = sessionId("Z-P4-0-SOFT_");
    auto log = createFile(root / L"manifest" / (id + ".txt"));
    auto monitor = createFile(root / L"data/raw" / (id + ".monitor.csv"));
    auto boundaries = createFile(root / L"data/raw" / (id + ".phases.csv"));
    monitor << "host_us,position_pulse,planned_pulse,planned_velocity_sdk,error_pulse,adc_clock_ms,adc_v\n";
    boundaries << "phase,edge,card_clock_ms,card_tick\n";
    log << "session=" << id << "\noperator_confirmation=" << protocol
        << "\nbuild=" << __DATE__ << ' ' << __TIME__ << '\n';
    log << "repeat_from_unloaded=" << repeat << '\n';
    printPlan(log, repeat);
    std::cout << "会话 " << id << '\n';

    Recorder card(log);
    auto previousMonitor = Clock::time_point{};
    const auto monitorFrom = Clock::now();
    double minimum = unloaded, maximum = loaded;
    Axis motor(card, log, [&](const State& state) {
        const auto now = Clock::now();
        require(previousMonitor == Clock::time_point{} || now - previousMonitor <= monitorGap,
                "Monitoring gap exceeded 50 ms");
        previousMonitor = now;
        require(state.x >= minimum && state.x <= maximum &&
                std::abs(state.planV) <= pressSpeed + .01, "Position or velocity outside motion envelope");
        require(std::abs(state.error) < follow && std::abs(state.x - state.planX) < follow,
                "Following error reached 500 pulse");
        double volts = 0;
        unsigned long stamp = 0;
        const auto rc = GTN_GetAdc(core, 1, &volts, 1, &stamp);
        require(rc == 0 && std::isfinite(volts) && std::abs(volts) < 9.99,
                "AI1 read failed or saturated");
        monitor << std::chrono::duration_cast<std::chrono::microseconds>(now - monitorFrom).count()
                << ',' << state.x << ',' << state.planX << ',' << state.planV << ',' << state.error
                << ',' << stamp << ',' << volts << '\n';
    });

    bool watchActive = false, complete = false;
    CardClock before{};
    try {
        require(!stopRequested(), "Operator stop");
        card.connect();
        // The first reads must admit the confirmed contact position as well as the whole path.
        minimum = unloaded - pulsePerMm * positionTol;
        maximum = loaded + pulsePerMm * positionTol;
        preflight(card, motor, log, repeat);
        const auto tick = verifyCorePeriod(card, log);
        require(tick == 50000, "Watch tick differs from confirmed 50 us");
        card.configure(watchChannels);
        before = readClock(card, log, "watch_before");
        card.start();
        watchActive = true;
        const auto armed = card.info("started");
        require(armed.run && armed.varCount == watchChannels.size(), "Watch did not start");

        const auto mark = [&](const char* phase, const char* edge) {
            const auto clock = readClock(card, log, std::string(phase) + "_" + edge);
            boundaries << phase << ',' << edge << ',' << clock.ms << ',' << clock.tick << '\n';
        };
        previousMonitor = {};
        sequence(repeat, [&](const char* phase, long from, long to) {
            motor.readyAt(from, nullptr, "");
            motor.setTrap(to, pressSpeed, pressAcceleration, log, phase, tick);
            motor.readyAt(from, nullptr, "");
            mark(phase, "begin");
            motor.issue();
            motor.settle(from, to, std::abs(mm(to - from)) / pressSpeed + 2.0, nullptr, phase);
            mark(phase, "end");
        }, [&](const char* phase, long expected, std::chrono::seconds duration) {
            std::cout << phase << " " << expected << " pulse, " << duration.count() << " s\n" << std::flush;
            mark(phase, "begin");
            const auto until = Clock::now() + duration;
            TailWindow tail;
            do {
                require(!stopRequested(), "Operator stop");
                const auto state = motor.read();
                require(state.atTailPosition(expected) && std::abs(state.planV) <= velocityTol,
                        "Hold lost its stationary position");
                const bool tracking = tail.open;
                const auto begin = tail.startUs;
                tail.extend(Axis::hostUs(Clock::now()), state.x);
                require(!tracking || begin == tail.startUs, "Position drift or monitoring gap during hold");
                std::this_thread::sleep_for(sampleWait);
            } while (Clock::now() < until);
            mark(phase, "end");
        });
        complete = true;
    } catch (const std::exception& error) {
        motor.abort(log);
        log << "error=" << error.what() << '\n';
        std::cerr << error.what() << '\n';
    }

    if (watchActive) {
        try {
            card.stop();
            const auto after = readClock(card, log, "watch_after");
            const auto stopped = card.info("stopped");
            require(!stopped.run && stopped.varCount == watchChannels.size(), "Invalid stopped Watch");
            auto raw = createFile(root / L"data/raw" / (id + ".watch.csv"));
            auto batches = createFile(root / L"data/raw" / (id + ".batches.csv"));
            batches << "column,channel_code,host_read_begin_us,host_read_end_us,frames,rc,overflow\n";
            const auto data = readColumns(log, batches, monitorFrom, 500000, watchChannels);
            saveWatch(raw, data);
            const auto afterRead = card.info("after_read");
            require(data.aligned && afterRead.head == stopped.head && afterRead.time == stopped.time,
                    "Watch columns differ in length, are truncated or changed");
            const auto& ticks = data.columns.front();
            require(ticks.size() > 2, "Watch frames missing");
            for (std::size_t i = 0; i < ticks.size(); ++i) {
                const auto decode = [](double value) {
                    require(std::isfinite(value) && std::trunc(value) == value &&
                            value >= -2147483648.0 && value <= 4294967295.0, "Invalid Watch tick");
                    return static_cast<Tick>(static_cast<std::int64_t>(value));
                };
                const auto tick = decode(ticks[i]);
                require(tick - before.tick <= after.tick - before.tick, "Watch clock is outside bracket");
                if (i) require(tick - decode(ticks[i - 1]) == 1, "Watch tick discontinuity");
            }
            log << "watch_frames=" << ticks.size() << '\n';
        } catch (const std::exception& error) {
            log << "watch_error=" << error.what() << '\n';
            complete = false;
        }
    }
    card.cleanup();
    complete = complete && card.cleanupOk && watchActive;
    log << "outcome=" << (complete ? "captured_pending_independent_review" : "incomplete") << '\n';
    std::cout << (complete ? "captured_pending_independent_review" : "incomplete") << '\n';
    return complete ? 0 : 1;
}
}  // namespace

int main(int argc, char** argv) {
    try {
        if (argc == 2 && std::string(argv[1]) == "--plan") {
            printPlan(std::cout);
            return 0;
        }
        if (argc == 2 && std::string(argv[1]) == "--self-test") {
            selfTest();
            return 0;
        }
        if (argc == 2 && std::string(argv[1]) == "--preflight") return readOnly(false);
        if (argc == 2 && std::string(argv[1]) == "--preflight-repeat") return readOnly(true);
        const bool repeat = argc == 2 && std::string(argv[1]) == "--repeat";
        require(argc == 1 || repeat, "Unknown argument");
        SetConsoleOutputCP(CP_UTF8);
        printPlan(std::cout, repeat);
        std::cout << "核对现场、保护和执行范围后输入协议 ID 开始。Q 退出 > " << std::flush;
        std::string input;
        if (!std::getline(std::cin, input) || input != protocol) return 0;
        require(SetConsoleCtrlHandler(onCtrl, TRUE), "Cannot install console cancellation handler");
        return run(repeat);
    } catch (const std::exception& e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
