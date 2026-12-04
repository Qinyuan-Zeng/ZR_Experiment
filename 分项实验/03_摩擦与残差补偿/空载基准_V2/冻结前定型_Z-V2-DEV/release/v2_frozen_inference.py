"""V2, 5 ms causal inference. Standard library only; input histories are native 50 us frames."""
from bisect import bisect_right
import json
import math
from pathlib import Path

DT = .005
TICK = .00005
LO, HI, VMAX = 10000, 22000, 20000
REQUIRED_NATIVE_HISTORY = 661


def estimate(enc, plan_x, plan_v_native, lag_frames):
    """All input arrays end at the current frame. Planner velocity is pulse/native tick."""
    if min(len(enc),len(plan_x),len(plan_v_native)) < 601+lag_frames:
        raise ValueError("5 ms step requires a causal native history")
    i = -1-lag_frames
    def vel(x, k):
        return (float(x[k])-float(x[k-500]))/.025
    def acc(x, k):
        return (float(x[k])-2*float(x[k-300])+float(x[k-600]))/(.015**2)
    def pv(k):
        return float(plan_v_native[k])/TICK
    planned = pv(-1)
    delta = abs(planned)-abs(pv(-101))
    return (float(enc[-1]), pv(i)+.5*(vel(enc,i)-vel(plan_x,i)),
            (pv(i)-pv(i-100))/DT+.5*(acc(enc,i)-acc(plan_x,i)),vel(enc,-1),
            abs(planned)>=1590 and abs(delta)<=25, delta < -25)


def clipped(x,v):
    return max(LO,min(HI,x)),max(-VMAX,min(VMAX,v))


def blend(speed):
    q=min(speed/2000,1.)
    return q*q*(3-2*q)


def evolve(value,moving,charge_tau,release_tau):
    charge=moving/charge_tau
    rate=charge+(1-moving)/release_tau
    end=charge/rate
    return end+(value-end)*math.exp(-DT*rate)


class Features:
    def __init__(self, structure, prev_return_dir, pre_hold_s):
        self.structure=structure
        self.direction=int(prev_return_dir or 0)
        if self.direction not in (-1,0,1):
            raise ValueError("previous direction must be -1, 0 or +1")
        if pre_hold_s is not None and (not math.isfinite(pre_hold_s) or pre_hold_s<0):
            raise ValueError("invalid pre-hold age")
        self.arr=self.peak=0.
        self.slow=math.exp(-pre_hold_s/3.) if pre_hold_s is not None else 0.

    def step(self,x,v):
        speed=abs(v)
        if speed>500:
            self.direction=1 if v>0 else -1
        d=self.direction or 1  # deterministic finite fallback; separately report history validity
        moving=blend(speed)
        stop=1-moving
        self.peak=max(speed,self.peak*math.exp(-DT/2.))
        self.arr=evolve(self.arr,moving,.03,.25)
        self.slow=evolve(self.slow,moving,.05,3.)
        at=(x-LO)/1000
        node=min(int(at),11)
        frac=at-node
        side=int(d<0)
        vals=[0.]*(57 if self.structure=="original_57" else 60)
        m=side*13+node
        vals[m:m+2]=[moving*(1-frac),moving*frac]
        h=m+26
        vals[h:h+2]=[d*stop*(1-frac),d*stop*frac]
        vals[52+side]=moving*speed/1000
        if self.structure=="original_57":
            vals[54:57]=[d*stop*self.peak/1000,d*self.arr,d*self.slow]
        else:
            i=54+side*3
            vals[i:i+3]=[d*stop*self.peak/1000,d*stop*self.arr,d*stop*self.slow]
        return vals,d


def mechanism(params,x,v,a,direction):
    pos=params["position"]
    nodes=pos["node_pulse"]
    y=pos["current_raw"]
    i=min(max(0,bisect_right(nodes,x)-1),len(nodes)-2)
    ip=y[i]+(y[i+1]-y[i])/(nodes[i+1]-nodes[i])*(x-nodes[i])
    speed=abs(v)
    intercept,slope=params["friction"][str(direction)]
    return ip+params["alpha"]*a+blend(speed)*(intercept+slope*speed/1000)


class Anchor:
    def __init__(self,tau):
        self.alpha=1-math.exp(-DT/tau) if tau else 0.
        self.value=0.
        self.reset_trial()

    def reset_trial(self):
        self.streak=0
        self.active=False
        self.frozen=False

    def step(self,v,model_raw,current_raw,allowed,freeze):
        prev=self.value
        self.frozen=self.frozen or freeze
        if not self.alpha or self.frozen:
            return prev
        speed=abs(v)
        if not allowed or speed<1600:
            self.active=False
            self.streak=0
            return prev
        if not self.active:
            self.streak=self.streak+1 if speed>=2000 else 0
            if self.streak<5:
                return prev
            self.active=True
        self.value+=self.alpha*(current_raw-model_raw-self.value)
        return prev


class ZRA_BaseModel_V2:
    """Instantiate once per acquisition launch; reset before each new trial."""
    def __init__(self,model,*,anchor_enabled=True):
        self.params=model["mechanism"]
        self.structure=model["structure"]
        self.lag_frames=model["lag_frames"]
        self.coeff=model["coefficients"]
        if (self.structure not in ("original_57","decoupled_dir_60")
                or self.lag_frames not in (0,40,60)
                or len(self.coeff)!=(57 if self.structure=="original_57" else 60)
                or not all(math.isfinite(v) for v in self.coeff)):
            raise ValueError("invalid model shape")
        tau=model["tau_anchor"]
        if tau not in (0,.25,.5):
            raise ValueError("invalid anchor time constant")
        self.anchor=Anchor(tau if anchor_enabled else 0)
        self.state=None

    def reset(self,prev_return_dir,pre_hold_s):
        self.state=Features(self.structure,prev_return_dir,pre_hold_s)
        self.reference_direction=int(prev_return_dir or 0)
        self.anchor.reset_trial()

    def step(self,encoder_history,planner_position_history,planner_velocity_history,
             current_feedback_raw,*,contact_risk=False):
        """Native histories end at this tick. Current feedback can affect the next tick only."""
        if self.state is None:
            raise ValueError("reset must precede step")
        x,v,a,vref,cruise,braking=estimate(
            encoder_history,planner_position_history,planner_velocity_history,self.lag_frames)
        reference_v=estimate(
            encoder_history,planner_position_history,planner_velocity_history,0)[1]
        if not all(math.isfinite(z) for z in (x,v,a,vref,reference_v,current_feedback_raw)):
            raise ValueError("invalid source sample")
        strict_position=LO<=x<=HI
        strict_speed=abs(v)<=VMAX
        if abs(vref)>500:
            self.reference_direction=1 if vref>0 else -1
        strict_reference=(strict_position and abs(vref)<=VMAX and abs(reference_v)<=VMAX
                          and bool(self.reference_direction))
        xx,vv=clipped(x,v)
        f,d=self.state.step(xx,vv)
        allowed=cruise and strict_reference and strict_speed and bool(self.state.direction)
        r0=mechanism(self.params,xx,vv,a,d)
        residual=math.fsum(c*val for c,val in zip(self.coeff,f))
        pred=r0+residual
        bias=self.anchor.step(vv,pred,float(current_feedback_raw),allowed,braking or contact_risk)
        value=pred+bias
        if not math.isfinite(value):
            raise ValueError("nonfinite model result")
        return dict(I0_hat=value,mechanism_raw=r0,residual_raw=residual,anchor_bias=bias,
                    strict_position=strict_position,strict_speed=strict_speed,
                    strict_domain=strict_position and strict_speed,
                    strict_reference=strict_reference,history_known=bool(self.state.direction))


def load_model(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))
