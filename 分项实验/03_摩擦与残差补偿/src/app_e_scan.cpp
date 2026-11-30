// Share the qualified TRAP/Watch primitives without changing the sealed E02 source.
#include "closeout_capture.cpp"
#include <process.h>
#include <memory>

namespace {
int runApplicationBatch(const std::string& protocol, const std::string& attempt)
{
    require(protocol == "Z-E-APP-01" && safeId(attempt), "invalid_closeout_identifier");
    const auto root = rootDirectory();
    const auto dir = root / L"应用导向E" / "manifest" / protocol / "attempts" / attempt;
    require(!fs::exists(dir / "native.txt") && readFields(dir / "pre.txt").at("ready") == "1",
            "closeout_missing_precheck_or_existing_attempt");
    std::ifstream in(dir / "request.txt");
    Limits l{};
    int count = 0;
    require(bool(in >> l.lo >> l.hi >> l.reserve >> l.follow >> l.stop >> l.response >> count) &&
            l.lo >= 0 && l.lo < 8000 && l.hi > 24000 && l.hi <= 37000 &&
            l.reserve >= 1 && l.follow >= 1 && l.follow <= 500 && l.stop > 0 && l.response >= 0 && l.response <= 1000 &&
            count >= 1 && count <= 3, "invalid_closeout_limits_or_batch_size");
    std::vector<Trial> trials;
    for (int i = 0; i < count; ++i) {
        Trial t{};
        int segments = 0;
        Segment leg{};
        require(bool(in >> t.id >> t.from >> segments >> leg.target >> leg.speed >> leg.acc >> leg.dec >> leg.hold)
                && safeId(t.id) && segments == 1 && t.from >= 10000 && leg.target <= 22000
                && leg.target > t.from && (leg.hold == 2000 || leg.hold == 4000)
                && leg.acc == leg.dec, "invalid_application_trial");
        const bool shallow = t.id.size() >= 3 && t.id.substr(t.id.size() - 3) == "-P1";
        if (shallow) {
            require(t.from == 15500 && leg.target == 16500 && leg.speed == 0.5
                    && leg.acc == 20 && leg.hold == 2000, "invalid_shallow_approach");
        } else {
            require((leg.speed == 6 || leg.speed == 12) && (leg.acc == 450 || leg.acc == 550),
                    "invalid_application_trap_parameters");
        }
        t.legs.push_back(leg);
        require(std::none_of(trials.begin(), trials.end(), [&](const auto& item) { return item.id == t.id; }),
                "duplicate_closeout_trial");
        trials.push_back(t);
    }
    std::string extra;
    require(!(in >> extra), "unexpected_closeout_request_data");
    require(fs::is_regular_file(dir / "release.receipt"), "missing_E_release_receipt");
    require(line("Type START to execute this batch: ") == "START", "closeout_batch_cancelled");
    require(SetConsoleCtrlHandler(onCtrl, TRUE) != FALSE, "cannot_install_closeout_stop_handler");

    const auto rawDir = root / L"应用导向E" / "data" / "raw" / protocol / attempt;
    fs::create_directories(rawDir);
    auto log = createFile(dir / "native.txt");
    auto guardLog = createFile(rawDir / "guard.csv");
    guardLog << "host_us,encoder_card_ms,position_pulse,planner_mm_s,estimated_abs_mm_s,following_error_pulse,status,velocity_host_begin_us,velocity_host_end_us,velocity_pulse_ms,velocity_card_ms,rc_velocity\n";
    Recorder card(log);
    Guard guard(l, guardLog);
    Axis motor(card, log, [&](const State& s) { guard.check(s); });
    bool complete = false;
    try {
        card.connect();
        require(verifyCorePeriod(card, log) == tickNs, "closeout_requires_50_us_core");
        motor.setFollowLimit(l.follow);
        double smooth = 0, abrupt = 0;
        card.check("GTN_GetStopDec", GTN_GetStopDec(core, axis, &smooth, &abrupt));
        log << "smooth_stop_dec_pulse_ms2=" << smooth << "\nabrupt_stop_dec_pulse_ms2=" << abrupt << '\n';
        require(std::isfinite(smooth) && smooth >= l.stop && std::isfinite(abrupt) && abrupt > 0,
                "closeout_stop_readback_failed");
        const auto initial = motor.read();
        unsigned long clock = 0;
        card.check("GTN_GetClock", GTN_GetClock(core, &clock));
        require(clock - initial.encoderClock <= 50 && initial.idle() &&
                std::abs(initial.x - initial.planX) <= 10, "closeout_initial_readback_failed");
        double pos = initial.x;
        for (const auto& t : trials) {
            clearance(l, pos, t.start(), transferCap);
            pos = t.start();
            for (const auto& leg : t.legs) {
                clearance(l, pos, leg.target, measurementCap);
                pos = leg.target;
            }
        }
        complete = true;
        for (const auto& t : trials) {
            if (!capture(card, motor, guard, l, rawDir, t)) {
                complete = false;
                break;
            }
        }
    } catch (const std::exception& e) {
        motor.abort(log);
        log << "reason=" << e.what() << '\n';
        std::cerr << e.what() << '\n';
    }
    card.cleanup();
    complete = complete && card.cleanupOk;
    log << "outcome=" << (complete ? "complete" : "incomplete") << '\n';
    return complete ? 0 : 1;
}
}

int main(int argc, char** argv)
{
    try {
        if (argc == 2 && std::string(argv[1]) == "--state") return readStatus();
        if (argc == 4 && std::string(argv[1]) == "--run-batch")
            return runApplicationBatch(argv[2], argv[3]);
        require(argc == 1, "invalid_application_entry_arguments");
        wchar_t* value = nullptr;
        size_t size = 0;
        const auto rc = _wdupenv_s(&value, &size, L"USERPROFILE");
        std::unique_ptr<wchar_t, decltype(&free)> profile(value, &free);
        require(rc == 0 && value, "USERPROFILE missing");
        const auto python = fs::path(value) / L".cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe";
        const auto script = rootDirectory() / L"应用导向E" / L"run_app_e.py";
        require(fs::is_regular_file(python) && fs::is_regular_file(script), "Project Python runtime or controller missing");
        const auto quoted = L"\"" + script.wstring() + L"\"";
        const wchar_t* args[] = {python.c_str(), L"-X", L"utf8", L"-B", quoted.c_str(), L"menu", nullptr};
        const auto result = _wspawnv(_P_WAIT, python.c_str(), args);
        require(result >= 0, "Cannot start application E controller");
        return static_cast<int>(result);
    } catch (const std::exception& e) {
        std::cerr << "Application E: " << e.what() << '\n';
        return 1;
    }
}
