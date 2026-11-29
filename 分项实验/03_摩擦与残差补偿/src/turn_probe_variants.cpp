// Reuse the frozen D01 backend without changing its source or historical binary.
#define wmain original_d01_entry
#include "turn_probe_diag.cpp"
#undef wmain

namespace {
constexpr std::array<Route, 3> variants{{
    {"LONG", 18000, 15000, 18000, 10, 10, 400, 400, 1000},
    {"SHIFT", 18000, 16000, 18000, 10, 10, 400, 400, 1000},
    {"SOFT", 17000, 15000, 17000, 10, 10, 300, 300, 1000},
}};

int transfer(const Route& route, const fs::path& path, const Limits& l)
{
    require(fs::is_directory(path) && !fs::exists(path/"transfer.txt"), "Invalid transfer record");
    require(readFields(path/"before_transfer.txt").at("ready") == "1", "Independent transfer precheck missing");
    require(line("Type TRANSFER to stage the diagnostic: ") == "TRANSFER", "Cancelled");
    require(SetConsoleCtrlHandler(onCtrl,TRUE)!=FALSE, "Stop handler unavailable");
    auto log = createFile(path/"transfer.txt");
    auto sdk = createFile(path/"transfer_sdk.csv");
    Recorder card(log);
    Guard guard(l,sdk);
    guard.cap = 5;
    double low = 16990, high = 18010;
    Axis motor(card,log,[&](const State& s){
        require(s.x >= low-10 && s.x <= high+10, "Transfer left checked segment");
        guard.check(s);
    });
    try {
        card.connect();
        require(verifyCorePeriod(card,log)==50000,"Unexpected card cycle");
        double smooth=0, abrupt=0;
        card.check("GTN_GetStopDec",GTN_GetStopDec(core,axis,&smooth,&abrupt));
        require(std::isfinite(smooth) && smooth>=l.stop && std::isfinite(abrupt) && abrupt>0,
                "Site stop deceleration invalid");
        motor.setFollowLimit(l.follow);
        const auto start=motor.read();
        const double need=l.reserve+l.follow+10+5*l.response+25/(2*l.stop);
        unsigned long now=0;
        card.check("GTN_GetClock",GTN_GetClock(core,&now));
        require(now-start.encoderClock<=50 && start.idle() && std::abs(start.x-start.planX)<=10 &&
                start.x>=low && start.x<=high &&
                std::min(start.x,double(route.start))-l.lo>=need &&
                l.hi-std::max(start.x,double(route.start))>=need, "Transfer preconditions failed");
        low=std::min(start.x,double(route.start));
        high=std::max(start.x,double(route.start));
        motor.setTrap(route.start,2,400,log,"transfer",50000);
        motor.issue();
        motor.settle(static_cast<long>(std::lround(start.x)),route.start,4,nullptr,"transfer");
        const auto deadline=Clock::now()+1s;
        while (Clock::now()<deadline) {
            require(!stopRequested(),"Operator stop");
            const auto s=motor.read();
            if (s.idle() && std::abs(s.x-route.start)<=2 && std::abs(s.planX-route.start)<=1) {
                card.cleanup();
                require(card.cleanupOk, "Transfer card cleanup failed");
                log<<"outcome=complete\n";
                return 0;
            }
            std::this_thread::sleep_for(5ms);
        }
        throw std::runtime_error("Transfer did not reach first-knot tolerance");
    } catch (const std::exception& e) {
        motor.abort(log);
        log<<"outcome=incomplete\nreason="<<e.what()<<'\n';
        throw;
    }
}
}

int wmain(int argc,wchar_t** argv)
{
    try {
        if (argc==2 && std::wstring(argv[1])==L"--state") return readStatus();
        require(argc>=3,"Use the Codex diagnostic runner.");
        const std::wstring operation=argv[1];
        const auto name=fs::path(argv[2]).string();
        const auto r=std::find_if(variants.begin(),variants.end(),[&](const Route& item){return item.id==name;});
        require(r!=variants.end(),"Unknown diagnostic route");
        if (argc==3 && operation==L"--plan") {
            std::cout<<"time_ms,position_pulse,velocity_pulse_ms\n"<<std::setprecision(17);
            for (const auto& k:knots(*r)) std::cout<<k.t<<','<<k.x<<','<<k.v<<'\n';
            return 0;
        }
        require(argc==4 && (operation==L"--capture" || operation==L"--transfer"),"Invalid diagnostic arguments");
        const fs::path path(argv[3]);
        std::ifstream in(path/"limits.txt");
        Limits l{};
        require(bool(in>>l.lo>>l.hi>>l.reserve>>l.follow>>l.stop>>l.response>>l.table) &&
                l.lo==0 && l.hi==37000 && l.reserve==4000 && l.follow==500 &&
                l.stop==.99 && l.response==50 && l.table==1,"Diagnostic protection differs from approved baseline");
        return operation==L"--capture" ? capture(*r,path,l) : transfer(*r,path,l);
    } catch (const std::exception& e) {
        std::cerr<<e.what()<<'\n';
        return 1;
    }
}
