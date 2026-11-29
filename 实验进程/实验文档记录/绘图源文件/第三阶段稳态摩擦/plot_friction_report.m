function plot_friction_report(waveformOnly,fitOnly,validationOnly)
if nargin==0, waveformOnly=false; end
if nargin<2, fitOnly=false; end
if nargin<3, validationOnly=false; end
out=fileparts(mfilename('fullpath'));
root=fullfile(out,'..','..','..','..');
base=fullfile(root,'分项实验','03_摩擦与残差补偿');
id='Z-AF-20261126-03';
folder=fullfile(base,'results','formal_a',id);
p=readtable(fullfile(folder,'pairs.csv'),TextType='string');
z=readtable(fullfile(folder,'profiles.csv'),TextType='string');
models=jsondecode(fileread(fullfile(base,'manifest','formal_a',id,'models_frozen.json')));
blue=[0 .447 .741]; orange=[.85 .325 .098]; gray=[.35 .35 .35];
colors=[blue;orange];
if ~fitOnly && ~validationOnly
pair=p(p.pair=="R1-V20000",:);
raw=readtable(fullfile(base,'data','raw',pair.session+".csv"),TextType='string');
f=canvas(2,1,500);

units={'重建速度（脉冲/s）','反馈电流（mA）'};
for k=1:2
    a=tile(units{k},'');
    for j=1:2
        d=3-2*j;
        r=raw(raw.speed_mm_s==20 & raw.direction==d & raw.stage=="scan" & raw.valid==1,:);
        assert(~isempty(r),'Representative scan missing');
        t=r.t_s-r.t_s(1);
        y=1.2*r.current_fb_raw;
        if k==1
            y=nan(size(t));
            for i=1:numel(t)
                lo=find(t<=t(i)-.05,1,'last');
                hi=find(t>=t(i)+.05,1,'first');
                if ~isempty(lo) && ~isempty(hi)
                    y(i)=1000*(r.x_mm(hi)-r.x_mm(lo))/(t(hi)-t(lo));
                end
            end
        end
        plot(a,t,y,Color=colors(j,:),LineWidth=1.2,DisplayName=pick(j,'正向','反向'));
        mask=r.x_mm>=10 & r.x_mm<=22;
        plot(a,t(mask),y(mask),Color=colors(j,:),LineWidth=2.7,HandleVisibility='off');
    end
    if k==1, leg(a); else, xlabel(a,'相对采样时间（s）',FontName='SimSun'); end
end
finish(f,'13_waveforms');
if waveformOnly, return; end
f=canvas(2,1,500);
vv=[2000 10000 40000]; cc=[blue;gray;orange]; styles={'-','--','-.'};
for j=1:2
    yp=pick(j,'positive_raw','negative_raw');
    a=tile('摩擦残差（mA）',pick(j,'(a) 正向','(b) 反向'));
    for k=1:3
        M=zeros(49,5);
        for n=1:5
            q=sortrows(z(z.speed==vv(k)&z.round==n,:),'position_pulse');
            M(:,n)=1.2*q.(yp);
        end
        x=q.position_pulse;
        fill(a,[x;flipud(x)],[min(M,[],2);flipud(max(M,[],2))],cc(k,:),FaceAlpha=.08,EdgeColor='none',HandleVisibility='off');
        plot(a,x,mean(M,2),styles{k},Color=cc(k,:),LineWidth=1.5,DisplayName=string(vv(k))+" 脉冲/s");
    end
    xlim(a,[10000 22000]); if j==1,leg(a);else,xlabel(a,'位置（脉冲）',FontName='SimSun');end
end
finish(f,'14_spatial_profiles');
f=canvas(1,1,410);
a=tile('双向半差（mA）','');
v=unique(p.speed); M=zeros(numel(v),5);
for n=1:5
    q=sortrows(p(p.round==n,:),'speed');
    M(:,n)=1.2*q.half_diff_raw;
    c=blue*.36+.64;
    if n==5,c=orange;end
    h=plot(a,v,M(:,n),'-o',Color=c,MarkerSize=3,LineWidth=1,DisplayName=pick(1+(n==5),'第 1～4 轮','第 5 轮'));
    if n>1 && n<5,h.HandleVisibility='off';end
end
plot(a,v,mean(M,2),'k-',LineWidth=2,DisplayName='五轮均值');
xlabel(a,'指令速度幅值（脉冲/s）',FontName='SimSun');leg(a);
finish(f,'15_speed_repeats');
end
validationModes=[false true];
if fitOnly, validationModes=false; end
if validationOnly, validationModes=true; end
for validation=validationModes
    f=canvas(2,1+validation,410+160*validation);
    for j=1:2
        a=tile('摩擦电流（mA）',pick(j,'(a) 正向','(b) 反向'));
        vf=pick(j,'positive_velocity_pulse_s','negative_velocity_pulse_s');
        yf=pick(j,'positive_raw','negative_raw');
        q=z(z.split==pick(1+validation,"development","independent_session"),:);
        [G,nominal]=findgroups(q.speed);
        speed=splitapply(@mean,abs(q.(vf)),G);
        y=splitapply(@mean,1.2*q.(yf),G);
        if validation
            plot(a,speed,y,'-o',Color=blue,MarkerSize=3.5,LineWidth=1.3,DisplayName='实测位置均值');
        else
            for roundNumber=1:4
                rows=q(q.round==roundNumber,:);
                groups=findgroups(rows.speed);
                roundSpeed=splitapply(@mean,abs(rows.(vf)),groups);
                roundCurrent=splitapply(@mean,1.2*rows.(yf),groups);
                line=plot(a,roundSpeed,roundCurrent,'-',Color=[.56 .73 .84],LineWidth=.85,DisplayName='各轮均值');
                if roundNumber>1, line.HandleVisibility='off'; end
            end
            plot(a,speed,y,'o-',Color=blue,MarkerSize=3.5,LineWidth=1.5,DisplayName='四轮均值');
        end
        branch=pick(j,'x1','x_1');
        names=fieldnames(models.models.F1);
        branch=names{j};
        for m=0:1
            vline=linspace(min(speed),max(speed),150);
            coeff=models.models.(sprintf('F%d',m)).(branch);
            plot(a,vline,1.2*(coeff(1)+coeff(2)*vline/1000),pick(m+1,':','--'),Color=pick(m+1,gray,orange),LineWidth=1.6,DisplayName=sprintf('F%d',m));
        end
        xlim(a,[1000 41000]);if j==1,leg(a);end
        if ~validation,xlabel(a,'实测速度幅值（脉冲/s）',FontName='SimSun');continue,end
        b=nexttile(f.Children(1),j+2);style(b,'平均误差（mA）','');
        yline(b,0,':',Color=[.45 .45 .45],HandleVisibility='off');
        for m=0:1
            coeff=models.models.(sprintf('F%d',m)).(branch);
            err=y-1.2*(coeff(1)+coeff(2)*speed/1000);
            plot(b,speed,err,pick(m+1,':o','--s'),Color=pick(m+1,gray,orange),LineWidth=1.4,MarkerSize=3,DisplayName=sprintf('F%d',m));
        end
        xlim(b,[1000 41000]);xlabel(b,'实测速度幅值（脉冲/s）',FontName='SimSun');
        if j==1,leg(b);end
    end
    finish(f,pick(1+validation,'16_development_fit','17_independent_validation'));
end
    function f=canvas(rows,cols,height)
        f=figure(Visible='off',Color='white',Position=[30 30 880 height]);
        tiledlayout(f,rows,cols,Padding='compact',TileSpacing='compact');
    end
    function a=tile(label,heading)
        a=nexttile; style(a,label,heading);
    end
    function style(a,label,heading)
        hold(a,'on');box(a,'on');grid(a,'on');
        set(a,FontName='Times New Roman',FontSize=15,TickDir='in',GridColor=[.65 .65 .65],GridAlpha=.3,Layer='top');
        ylabel(a,label,FontName='SimSun',FontSize=16);
        if strlength(heading)>0,title(a,heading,FontName='SimSun',FontSize=16,FontWeight='normal');end
    end
    function leg(a)
        legend(a,Location='best',Box='off',FontName='SimSun',FontSize=13);
    end
    function finish(f,name)
        file=fullfile(out,name);
        savefig(f,[file '.fig']);exportgraphics(f,[file '.svg'],ContentType='vector');
        exportgraphics(f,[file '.png'],Resolution=400);close(f);
    end
    function x=pick(i,a,b)
        if i==1,x=a;else,x=b;end
    end
end