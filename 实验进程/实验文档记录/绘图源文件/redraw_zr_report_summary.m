function redraw_zr_report_summary()
% Revised report figures 6, 7, 11 and 12. Reads archived model scores,
% frozen position nodes, D validation predictions/metrics, B leave-tier-out
% scores and D matched-pair summary. Feedback conversion is 1.2 mA/count.
% Outputs FIG, SVG and 400 dpi PNG next to this script's report.
here=fileparts(mfilename('fullpath'));
root=fileparts(fileparts(fileparts(here)));
out=fullfile(fileparts(here),'ZR实验阶段报告','report_summary');
if ~isfolder(out), mkdir(out); end
pos=fullfile(root,'分项实验','01_位置相关空载电流辨识');
inertia=fullfile(root,'分项实验','02_等效惯性电流辨识','results');
scale=1.2;
blue=[0 .447 .741]; orange=[.851 .325 .098];
dark=[.23 .23 .23]; green=[.14 .47 .39]; violet=[.49 .34 .59];

cv=read(fullfile(pos,'results','BC_position','Z-BC_20261124-192404_01.model_scores.csv'));
speed=[0 2 10 40]; groups={'静态保持','恒速 2 mm/s','恒速 10 mm/s','恒速 40 mm/s'};
metric=cv.RMSE_raw; modelColors=[blue;green;orange;violet];
f=canvas(435);
tiledlayout(1,1,'Padding','compact','TileSpacing','compact');
for j=1
    nexttile; values=zeros(4,5);
    for i=1:4
        rows=cv.speed_0_is_B==speed(i);
        ids=cv.model_1to5(rows); values(i,ids)=scale*metric(rows).';
    end
    bars=barh(1:4,values(:,2:5),.8);
    paint(bars,modelColors);
    groupAxis(groups); xlim([0 ceil(max(values(:,2:5),[],'all')/5)*5]);
    titles={'均方根误差'};
    label(titles{j});
    xlabel('电流误差（mA）','FontName','SimSun');
    top=text(.025,.965,sprintf('常值模型（mA）   %.1f / %.1f / %.1f / %.1f',values(:,1)), ...
        'Units','normalized','VerticalAlignment','top','FontName','SimSun','FontSize',10);
    ylim([.03 4.55]);
    if j==1, key=legend(bars,{'线性','二次','分段线性','PCHIP'},'FontName','SimSun','Box','off','NumColumns',4); end
end
key.Layout.Tile='south';
savePlot(f,out,6);

id="Z-D_20261124-203450_02";
d=@(suffix) read(fullfile(pos,'results','D',id,id+"."+suffix+".csv"));
P=d("center_predictions"); M=d("full_metrics");
N=sortrows(read(fullfile(pos,'models','position_B_primary_v1.nodes.csv')),'position_pulse');
P=P(isfinite(P.B_raw) & isfinite(P.current_raw),:);
lower=100*floor(scale*min([N.current_raw;P.current_raw])/100);
upper=100*ceil(scale*max([N.current_raw;P.current_raw])/100);
f=canvas(620); tiledlayout(2,2,'Padding','compact','TileSpacing','compact');
for j=1:3
    if j==3, nexttile([1 2]); else, nexttile; end
    phase="D"+j; allRows=P(P.stage==phase,:); speeds=unique(allRows.speed_pulse_s);
    h=plot(N.position_pulse/1000,scale*N.current_raw,'-','Color',dark,'LineWidth',1.2);
    for i=1:numel(speeds)
        z=allRows(allRows.speed_pulse_s==speeds(i),:);
        m=M(M.stage==phase & M.scope=="all" & M.speed_pulse_s==speeds(i),:);
        assert(height(m)==1 && m.n==height(z));
        assert(abs(sqrt(mean(z.error_B_raw.^2))-m.rmse_raw)<1e-9);
        [g,x]=findgroups(z.position_pulse/1000);
        y=scale*splitapply(@mean,z.current_raw,g);
        if j<3
            lo=scale*splitapply(@min,z.current_raw,g);
            hi=scale*splitapply(@max,z.current_raw,g);
            h(i+1)=errorbar(x,y,y-lo,hi-y,'o','MarkerSize',3.5,'CapSize',3, ...
                'Color',blue,'MarkerFaceColor','w','LineWidth',.85);
            info(i)=string(sprintf('n = %d  /  RMSE %.2f mA',m.n,scale*m.rmse_raw));
        else
            colors=[blue;orange;green]; lines={'--','-.',':'};
            h(i+1)=plot(x,y,lines{i},'Color',colors(i,:),'LineWidth',1.5);
            info(i)=string(sprintf('%g mm/s   n = %d  /  RMSE %.2f mA', ...
                speeds(i)/1000,m.n,scale*m.rmse_raw));
        end
    end
    xlabel('位置（mm）','FontName','SimSun'); ylabel('双向中心电流（mA）','FontName','SimSun');
    xlim([1 31]); ylim([lower upper]);
    titles={'(a) 留出静态位置','(b) 同日另时段复测','(c) 留出恒速往返'};
    label(titles{j});
    if j<3, items=["冻结模型", "实测均值及范围   "+info(1)];
    else, items=["冻结模型",info(1:3)]; end
    legend(h,items,'Location','northwest','Box','off','FontName','SimSun','FontSize',9.3);
    clear h info
end
savePlot(f,out,7);

end

function t=read(path)
t=readtable(path,'TextType','string');
end

function f=canvas(h)
f=figure('Visible','off','Color','white','Position',[80 60 990 h], ...
    'DefaultAxesColor','white','DefaultAxesFontName','Times New Roman', ...
    'DefaultAxesFontSize',11,'DefaultTextFontName','Times New Roman', ...
    'DefaultAxesBox','on','DefaultAxesTickDir','in','DefaultAxesLineWidth',.75, ...
    'DefaultAxesXGrid','on','DefaultAxesYGrid','on','DefaultAxesGridAlpha',.13, ...
    'DefaultAxesNextPlot','add');
end

function label(text)
title(text,'FontName','SimSun','FontWeight','normal','FontSize',12);
end

function groupAxis(items)
set(gca,'YDir','reverse','YTick',1:numel(items),'YTickLabel',items,'YGrid','off');
end

function paint(bars,colors)
for j=1:numel(bars)
    bars(j).FaceColor=colors(j,:);
    bars(j).EdgeColor=.74*colors(j,:);
    bars(j).LineWidth=.6;
end
end

function savePlot(f,out,n)
stem=fullfile(out,sprintf('图%02d',n));
savefig(f,[stem '.fig']);
exportgraphics(f,[stem '.svg'],'ContentType','vector');
exportgraphics(f,[stem '.png'],'Resolution',400);
close(f)
end
