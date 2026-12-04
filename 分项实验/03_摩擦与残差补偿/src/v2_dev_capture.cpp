// Development acquisition. Shares the verified card/Watch/TRAP primitives.
#include "matched_batch.hpp"
#include <deque>

namespace {
using namespace matched_batch;

constexpr double transferCap=5, measurementCap=25;
constexpr double lo=0, hi=37000, reserve=4000, follow=500, stopDec=.99, response=50;
constexpr Ns tickNs=50000;
constexpr short pvtTable=1;
struct Limits { double lo, hi, reserve, follow, stop, response; };
constexpr Limits limits{lo,hi,reserve,follow,stopDec,response};
struct Knot { double t, x, v; };
struct Trial {
    std::string id, backend;
    long start, target;
    double speed, acceleration;
    int holdMs;
    std::vector<Knot> knots;
};

void clearance(const Limits& l, double start, double end, double cap)
{
    const double need = l.reserve+l.follow+10+cap*l.response+cap*cap/(2*l.stop);
    require(std::min(start,end)-l.lo>=need && l.hi-std::max(start,end)>=need,
            "stopping_clearance_failed");
}

class Guard {
public:
    explicit Guard(const Limits& configured, std::ostream& stream) : l(configured), log(stream) {}
    double cap = transferCap;

    void check(const State& s)
    {
        require(s.x >= l.lo && s.x <= l.hi, "dev_feedback_outside_boundary");
        if (!positions.empty()) {
            const auto dt = s.encoderClock - positions.back().first;
            require(dt < 0x80000000UL, "dev_encoder_clock_reversed");
            // Submillisecond observations can differ in position at an equal SDK timestamp.
            if (dt == 0) {
                require(std::abs(s.x - firstInTick) <= cap + 2, "dev_encoder_jump_within_one_ms");
                positions.back().second = s.x;
            } else {
                positions.emplace_back(s.encoderClock, s.x);
                firstInTick = s.x;
            }
        } else {
            positions.emplace_back(s.encoderClock, s.x);
            firstInTick = s.x;
        }
        while (positions.size() > 2 && s.encoderClock - positions[1].first >= 20)
            positions.pop_front();
        const auto dt = s.encoderClock - positions.front().first;
        const double speed = dt >= 20 ? std::abs(s.x - positions.front().second) / dt : 0;
        log << Axis::hostUs(Clock::now()) << ',' << s.encoderClock << ',' << s.x << ','
            << s.planV << ',' << speed << ',' << s.error << ',' << s.status << '\n';
        require(std::abs(s.planV) <= cap && speed <= cap, "dev_velocity_protection_exceeded");
    }

private:
    const Limits& l;
    std::ostream& log;
    std::deque<std::pair<unsigned long, double>> positions;
    double firstInTick = 0;
};

const std::array<TWatchVar,5> diagnosticChannels{{
    {WATCH_VAR_PRF_LOOP,1,1},
    {WATCH_VAR_ENC_POS,axis,1},
    {WATCH_VAR_ATL_TORQUE,axis,1},
    {WATCH_VAR_PRF_POS,axis,1},
    {WATCH_VAR_PRF_VEL,axis,1},
}};

bool saveDiagnostic(Recorder& card,std::ostream& log,std::ostream& batches,std::ostream& raw,
                    Clock::time_point origin,Tick first,Tick last)
{
    card.stop();
    const auto before=card.info("stopped");
    const auto data=readColumns(log,batches,origin,300000,diagnosticChannels);
    const auto& cols=data.columns;
    const auto n=cols.front().size();
    bool ok=data.aligned && n==before.time;
    Tick previous=0;
    for (std::size_t i=0;i<n;++i) {
        raw<<i;
        for (const auto& c : cols) {
            raw<<',';
            if (i<c.size()) raw<<c[i];
            else ok=false;
        }
        raw<<'\n';
        const double time=cols.front()[i];
        if (!std::isfinite(time) || time!=std::trunc(time) || time<INT32_MIN || time>UINT32_MAX) {
            ok=false;
            continue;
        }
        const auto tick=static_cast<Tick>(static_cast<std::int64_t>(time));
        if ((i && tick-previous!=1) || tick-first>last-first) ok=false;
        previous=tick;
    }
    raw.flush();
    const auto after=card.info("after_read");
    return ok && !before.run && !after.run && after.time==before.time &&
           after.head==before.head && after.varCount==diagnosticChannels.size();
}


void validateSegment(const Knot& a,const Knot& b,double sign)
{
    const double dt=b.t-a.t;
    require(dt>0, "PVT knot time must increase");
    // Hermite curve in u=(t-a.t)/dt. Check endpoints and the interior velocity extremum.
    const double c=(3*(b.x-a.x)/dt)-(2*a.v+b.v);
    const double d=(2*(a.x-b.x)/dt)+(a.v+b.v);
    const auto check=[&](double u){
        const double speed=sign*(a.v+2*c*u+3*d*u*u);
        require(speed>=-1e-7 && speed<=20+1e-7,"PVT interior speed or direction invalid");
    };
    check(0); check(1);
    if (d!=0) {
        const double u=-c/(3*d);
        if (u>0 && u<1) check(u);
    }
    require(std::max(std::abs(2*c),std::abs(2*c+6*d))/dt<=.401,
            "PVT acceleration outside checked domain");
}

Trial loadTrial(const fs::path& request)
{
    std::ifstream in(request);
    Trial t{};
    std::size_t n=0;
    require(bool(in>>t.id>>t.backend>>t.start>>t.target>>t.speed>>t.acceleration>>t.holdMs>>n)
            && safeId(t.id) && t.start>=10000 && t.start<=22000 && t.target>=10000 && t.target<=22000
            && t.start!=t.target && t.speed>=2 && t.speed<=20 && t.acceleration>=50 && t.acceleration<=600
            && (t.holdMs==1000 || t.holdMs==4000),"invalid development trial");
    require((t.backend=="PVT" && n>=4 && n<=48) || (t.backend=="TRAP" && n==0),
            "invalid trajectory backend or knot count");
    for (std::size_t i=0;i<n;++i) {
        Knot k{};
        require(bool(in>>k.t>>k.x>>k.v) && std::isfinite(k.t) && k.t>=0 && k.t<=6500
                && k.x>=std::min(t.start,t.target) && k.x<=std::max(t.start,t.target)
                && std::abs(k.v)<=t.speed,"invalid PVT knot");
        t.knots.push_back(k);
    }
    std::string extra;
    require(!(in>>extra),"unexpected request data");
    if (n) {
        const auto& a=t.knots.front();
        const auto& b=t.knots.back();
        require(a.t==0 && a.x==t.start && b.x==t.target && a.v==0 && b.v==0,
                "PVT first or last knot invalid");
        for (std::size_t i=1;i<n;++i)
            validateSegment(t.knots[i-1],t.knots[i],t.start<t.target?1:-1);
    } else {
        require(std::abs(t.target-t.start)>t.speed*t.speed*1000/(t.acceleration-6.104),
                "TRAP travel cannot reach commanded speed after card quantization");
    }
    clearance(limits,t.start,t.target,measurementCap);
    return t;
}

void dumpKnots(const Trial& trial,std::ostream& out)
{
    out<<std::setprecision(17);
    for (std::size_t i=0;i<trial.knots.size();++i) {
        const auto& point=trial.knots[i];
        out<<"knot_"<<i<<'='<<point.t<<','<<point.x<<','<<point.v<<'\n';
    }
}

void validatePvt(const State& s, double following)
{
    require((s.status&enableMask) && !(s.status&faultMask) && !s.plus && !s.minus
            && s.mode==2 && s.planner==PROFILE_MODE_PVT,"PVT axis state invalid");
    require(std::isfinite(s.x) && std::isfinite(s.v) && std::isfinite(s.planX)
            && std::isfinite(s.planV) && std::isfinite(s.error) && s.x>=lo && s.x<=hi
            && std::abs(s.error)<=following && std::abs(s.x-s.planX)<=following,
            "PVT position or following error invalid");
}

template<class Read>
void waitReady(Read read,long target,double xTolerance,double planTolerance)
{
    const auto end=Clock::now()+1800ms;
    TailWindow window;
    while (Clock::now()<end) {
        require(!stopRequested(),"operator_stop");
        const auto s=read();
        const auto now=Axis::hostUs(Clock::now());
        if (s.idle() && std::abs(s.planV)<=velocityTol &&
            std::abs(s.x-target)<=xTolerance && std::abs(s.planX-target)<=planTolerance) {
            if (window.extend(now,s.x)) return;
        } else {
            window={};
        }
        std::this_thread::sleep_for(5ms);
    }
    throw std::runtime_error("stationary_window_timeout");
}

template<class Read>
void timedHold(Read read,Recorder& card,std::ostream& log,int duration,const char* label)
{
    const std::string name(label);
    event(card,log,name+"_begin");
    const auto end=Clock::now()+std::chrono::milliseconds(duration);
    do {
        require(!stopRequested(),"operator_stop");
        const auto s=read();
        require(!(s.status&movingMask) && std::abs(s.planV)<=velocityTol,
                "planner_moving_during_hold");
        std::this_thread::sleep_for(5ms);
    } while (Clock::now()<end);
    event(card,log,name+"_end");
}

void trapMove(Axis& motor,Recorder& card,std::ostream& log,long start,long target,
              double speed,double acceleration,const std::string& role)
{
    motor.setTrap(target,speed,acceleration,log,role.c_str(),tickNs);
    event(card,log,role+"_before");
    motor.issue();
    event(card,log,role+"_after");
    motor.settle(start,target,std::abs(target-start)/(1000*speed)+3,nullptr,role.c_str());
    event(card,log,role+"_settled");
}

template<class Read>
void pvtMove(const Trial& t,Recorder& card,Read read,std::ostream& log,bool& active)
{
    std::vector<double> time,position,velocity;
    for (const auto& k:t.knots) {
        time.push_back(k.t); position.push_back(k.x); velocity.push_back(k.v);
    }
    card.check("GTN_PvtTable",GTN_PvtTable(core,pvtTable,static_cast<long>(time.size()),
                                          time.data(),position.data(),velocity.data()));
    card.check("GTN_PvtTableSelect",GTN_PvtTableSelect(core,axis,pvtTable));
    card.check("GTN_SetPvtLoop",GTN_SetPvtLoop(core,axis,1));
    long count=0,loop=0;
    card.check("GTN_GetPvtLoop",GTN_GetPvtLoop(core,axis,&count,&loop));
    require(loop==1,"PVT did not read back as single execution");
    waitReady(read,t.start,2,1);
    require(!stopRequested(),"operator_stop");
    event(card,log,"approach_before");
    active=true;
    card.check("GTN_PvtStart",GTN_PvtStart(core,axisMask));
    event(card,log,"approach_after");
    const auto deadline=Clock::now()+std::chrono::duration<double,std::milli>(time.back()+2200);
    bool progressed=false;
    int settled=0;
    while (Clock::now()<deadline) {
        require(!stopRequested(),"operator_stop");
        const auto s=read();
        short table=0;
        double elapsed=0;
        card.check("GTN_PvtStatus",GTN_PvtStatus(core,axis,&table,&elapsed));
        require(table==pvtTable && std::isfinite(elapsed),"PVT table or clock invalid");
        progressed |= std::abs(s.planX-t.start)>10;
        settled = progressed && s.atTailPosition(t.target) && std::abs(s.planV)<=velocityTol
            ? settled+1 : 0;
        if (settled>=3) {
            active=false;
            event(card,log,"approach_settled");
            return;
        }
        std::this_thread::sleep_for(5ms);
    }
    throw std::runtime_error("PVT completion timeout");
}

int capture(const fs::path& folder)
{
    require(fs::is_directory(folder) && !fs::exists(folder/"native.txt"),"invalid or reused attempt");
    const auto t=loadTrial(folder/"request.txt");
    require(readFields(folder/"pre.txt").at("ready")=="1","independent precheck missing");
    require(line("Development acquisition confirmation: ")=="START","cancelled");
    require(SetConsoleCtrlHandler(onCtrl,TRUE)!=FALSE,"stop handler unavailable");
    auto log=createFile(folder/"native.txt");
    auto raw=createFile(folder/"watch.csv");
    auto batches=createFile(folder/"watch_batches.csv");
    auto guardLog=createFile(folder/"guard.csv");
    raw<<std::setprecision(17)<<"frame,card_tick_raw,encoder_position_raw,current_feedback_raw,planner_position_watch,planner_velocity_watch\n";
    guardLog<<"host_us,encoder_card_ms,position_pulse,planner_mm_s,estimated_abs_mm_s,following_error_pulse,status\n";
    batches<<"column,type,host_begin_us,host_end_us,count,rc,capacity\n";
    log<<"schema=v2_dev_watch_v1\nslot_id="<<t.id<<"\nbackend="<<t.backend
       <<"\nstart_pulse="<<t.start<<"\ntarget_pulse="<<t.target<<"\nhold_ms="<<t.holdMs<<'\n';
    dumpKnots(t,log);
    Recorder card(log);
    Guard guard(limits,guardLog);
    Axis motor(card,log,[&](const State& s){guard.check(s);});
    bool started=false,active=false,pvtMode=false,complete=false,aligned=false;
    Tick first=0;
    auto origin=Clock::now();
    try {
        card.connect();
        require(verifyCorePeriod(card,log)==tickNs,"Watch requires 50 us");
        motor.setFollowLimit(follow);
        long driveFollow=0;
        card.check("GTN_GetAxisPosErrLimit",GTN_GetAxisPosErrLimit(core,axis,&driveFollow));
        require(driveFollow>=0,"invalid hardware following limit");
        const double effectiveFollow=driveFollow>0?std::min(follow,double(driveFollow)):follow;
        double smooth=0, abrupt=0;
        card.check("GTN_GetStopDec",GTN_GetStopDec(core,axis,&smooth,&abrupt));
        require(std::isfinite(smooth) && smooth>=stopDec && std::isfinite(abrupt) && abrupt>0,
                "stop deceleration invalid");
        const auto trapRead=[&](){return motor.read();};
        const auto pvtRead=[&](){
            auto s=motor.feedback();
            validatePvt(s,effectiveFollow);
            guard.check(s);
            return s;
        };
        const auto initial=trapRead();
        waitReady(trapRead,static_cast<long>(std::lround(initial.x)),10,10);
        const auto at=trapRead();
        unsigned long now=0;
        card.check("GTN_GetClock",GTN_GetClock(core,&now));
        require(now-at.encoderClock<=50 && !(at.status&movingMask) && std::abs(at.planV)<=velocityTol
                && std::abs(at.x-at.planX)<=10,"fresh transfer state unconfirmed");
        clearance(limits,at.x,t.start,transferCap);
        int previousDirection=0;
        if (std::abs(at.planX-t.start)>1 || std::abs(at.x-t.start)>2) {
            const auto from=static_cast<long>(std::lround(at.x));
            if (from!=t.start) {
                trapMove(motor,card,log,from,t.start,2,20,"transfer");
                previousDirection=t.start>from?1:-1;
            } else {
                require(std::abs(at.planX-t.start)<=1,"transfer start inconsistent with planner");
            }
        }
        waitReady(trapRead,t.start,t.backend=="PVT"?2:10,t.backend=="PVT"?1:10);
        log<<"preceding_transfer_direction="<<previousDirection<<"\n";
        guard.cap=measurementCap;
        card.configure(diagnosticChannels);
        first=event(card,log,"watch_before");
        origin=Clock::now();
        card.start();
        started=true;
        std::this_thread::sleep_for(10ms);
        const auto watch=card.info("started");
        require(watch.run && watch.mode==WATCH_MODE_STATIC && watch.interval==interval
                && watch.varCount==diagnosticChannels.size(),"Watch configuration mismatch");
        timedHold(trapRead,card,log,1000,"setup_hold");
        if (t.backend=="PVT") {
            require(!stopRequested(),"operator_stop");
            card.check("GTN_PrfPvt",GTN_PrfPvt(core,axis));
            pvtMode=true;
            pvtMove(t,card,pvtRead,log,active);
            timedHold(pvtRead,card,log,t.holdMs,"hold");
            waitReady(pvtRead,t.target,10,2);
            card.check("GTN_PrfTrap",GTN_PrfTrap(core,axis));
            pvtMode=false;
            waitReady(trapRead,t.target,10,2);
        } else {
            trapMove(motor,card,log,t.start,t.target,t.speed,t.acceleration,"approach");
            timedHold(trapRead,card,log,t.holdMs,"hold");
        }
        complete=true;
    } catch (const std::exception& e) {
        log<<"reason="<<e.what()<<'\n';
        if (active) log<<"smooth_stop_rc="<<GTN_Stop(core,axisMask,0)<<'\n';
        motor.abort(log);
    }
    if (started) {
        try {
            const auto last=event(card,log,"watch_end_request");
            aligned=saveDiagnostic(card,log,batches,raw,origin,first,last+2000);
        } catch (const std::exception& e) {
            log<<"watch_error="<<e.what()<<'\n';
        }
    }
    card.cleanup();
    log<<"motion_complete="<<complete<<"\npvt_mode_unrestored="<<pvtMode
       <<"\nwatch_contiguous="<<aligned<<"\ncleanup_ok="<<card.cleanupOk<<'\n';
    if (complete && card.cleanupOk && !pvtMode && !stopRequested()) return aligned?0:2;
    return 1;
}
}

int wmain(int argc,wchar_t** argv)
{
    try {
        if (argc==2 && std::wstring(argv[1])==L"--state") return readStatus();
        if (argc==3 && std::wstring(argv[1])==L"--plan") {
            const auto t=loadTrial(fs::path(argv[2]));
            std::cout<<"plan_valid="<<t.id<<'\n';
            dumpKnots(t,std::cout);
            return 0;
        }
        if (argc==3 && std::wstring(argv[1])==L"--capture") return capture(fs::path(argv[2]));
        return 1;
    } catch (const std::exception& e) {
        std::cerr<<e.what()<<'\n';
        return 1;
    }
}

