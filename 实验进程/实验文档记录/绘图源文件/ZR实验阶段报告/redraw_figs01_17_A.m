function redraw_figs01_17_A()
% Redraw Figs 1-17 of ZR实验_第一阶段.docx uniformly in A (1 raw = 0.0012 A).
% All data are read directly from archived experimental results.
% Outputs: .fig, .svg, and 400 dpi .png in ZR实验阶段报告/final_A_N/

here = fileparts(mfilename('fullpath'));
root = fileparts(fileparts(fileparts(fileparts(here))));
out  = fullfile(root, '实验进程', '实验文档记录', 'ZR实验阶段报告', 'final_A_N');
if ~isfolder(out), mkdir(out); end

s1 = fullfile(root, '分项实验', '01_位置相关空载电流辨识');
s2 = fullfile(root, '分项实验', '02_等效惯性电流辨识');
s3 = fullfile(root, '分项实验', '03_摩擦与残差补偿');

k = 0.0012; % A / raw
blue   = [0.000 0.447 0.741];
orange = [0.851 0.325 0.098];
green  = [0.150 0.470 0.340];
violet = [0.420 0.280 0.640];
dark   = [0.250 0.250 0.250];
gray   = [0.350 0.350 0.350];
colors = [blue; orange; green; violet; gray];
styles = {'-', '--', '-.', ':', '-'};
marks  = {'o', 's', '^', 'd', 'x'};

bc = @(suffix) readt(fullfile(s1,'results','BC_position',"Z-BC_20261124-192404_01."+suffix+".csv"));
d1_id = "Z-D_20261124-203450_02";
d1 = @(suffix) readt(fullfile(s1,'results','D',d1_id,d1_id+"."+suffix+".csv"));

T = bc("references");
N = sortrows(readt(fullfile(s1,'models','position_B_primary_v1.nodes.csv')),'position_pulse');
B = T(T.phase=="B",:); x = N.position_pulse/1000; runs = unique(B.group,'stable');
curves = zeros(height(N),2); positive = zeros(height(N),2); negative = zeros(height(N),2);
for j = 1:2
    rows = sortrows(B(B.group==runs(j),:),'position');
    curves(:,j) = rows.ip; positive(:,j) = rows.positive; negative(:,j) = rows.negative;
end

% ================= Fig 01 =================
A  = readt(fullfile(s1,'data','raw','Z-A1_20261124-144034_01.csv'));
A2 = readt(fullfile(s1,'results','Z-A2_20261124-150201_03.windows.csv'));
S  = readt(fullfile(s1,'results','Z-A2_20261124-150201_03.repeatability.csv'));
sites = [8 16 24]; mid = .5:29.5; h = nan(30,3);
for j = 1:3
    z = A(A.stage=="hold" & A.target_mm==sites(j),:);
    t = z.t_s - z.t_s(1);
    h(:,j) = arrayfun(@(a) mean(z.current_fb_raw(z.valid==1 & t>=a & t<a+1)), 0:29).';
end
f = canvas1(colors, 490); tiledlayout(1,2,'Padding','compact','TileSpacing','compact');
ax = nexttile;
for j = 1:3, plot(mid, k*h(:,j), styles{j}, 'LineWidth', 1.3); end
xlim([0 30]); xlabel('连续保持时间（s）','FontName','SimSun'); ylabel('一秒平均电流（A）','FontName','SimSun');
ttl('(a) 连续保持'); holdLegend = lg(append(string(sites)," mm"), 'northeast');
nexttile;
handles = gobjects(1,2);
for j = 1:2
    direction = 3-2*j; offset = .26*direction;
    z = A2(A2.direction==direction,:);
    for site = sites
        a = z(z.position==site & isfinite(z.fourth_second_mean_raw),:);
        scatter(site+offset+linspace(-.12,.12,height(a)), k*a.fourth_second_mean_raw, 13, colors(j,:), ...
            'filled','MarkerFaceAlpha',.42,'HandleVisibility','off');
    end
    q = sortrows(S(S.direction==direction,:),'position'); mk = {'o','s'};
    handles(j) = errorbar(q.position+offset, k*q.mean_raw, k*q.repeat_std_raw, mk{j}, ...
        'LineWidth',1.1,'Color',colors(j,:),'MarkerFaceColor','w','CapSize',7);
end
xlim([5 27]); xticks(sites); xlabel('目标位置（mm）','FontName','SimSun'); ylabel('第 4 秒平均电流（A）','FontName','SimSun');
ttl('(b) 重复到位'); legend(handles,{'正向，n = 5','反向，n = 5'},'Location','northwest','Box','off','FontName','SimSun');
drawnow; ax.Units='normalized'; bpos=ax.Position;
holdLegend.Units='normalized'; lp=holdLegend.Position;
holdLegend.Position=[bpos(1)+.72*bpos(3), bpos(2)+.66*bpos(4), lp(3:4)];
inset = axes(f,'Position',[bpos(1)+.43*bpos(3),bpos(2)+.20*bpos(4),.48*bpos(3),.30*bpos(4)],'FontSize',8);
for j = 1:3, plot(mid(1:5), k*h(1:5,j), [styles{j} 'o'], 'MarkerSize',3,'LineWidth',.8); end
xlim([0 5]); xticks(0:5); title('0–5 s 放大','FontName','SimSun','FontSize',9,'FontWeight','normal');
savePlot(f, out, 1);

% ================= Fig 02 =================
f = canvas1(colors, 475);
plot(x, k*N.current_raw, '-', 'LineWidth', 1.4);
plot(x, k*mean(curves,2), '.', 'Color', colors(5,:), 'MarkerSize', 5);
xlim([1 31]); xlabel('位置（mm）','FontName','SimSun'); ylabel('双向中心电流（A）','FontName','SimSun');
lg({'冻结分段线性模型','静态建模节点'}, 'northwest');
savePlot(f, out, 2);

% ================= Fig 03 =================
f = canvas1(colors, 540); tiledlayout(2,1,'Padding','compact','TileSpacing','compact');
nexttile; plot(x, k*curves(:,1), '-', 'LineWidth', 1.35);
plot(x, k*curves(:,2), '--', 'LineWidth', 1.2); xlim([1 31]);
ylabel('双向中心电流（A）','FontName','SimSun'); ttl('(a) 两轮静态主网格');
lg({'第 1 轮','第 2 轮'}, 'northwest');
nexttile; plot(x, k*diff(curves,1,2), 'LineWidth', 1.15); yline(0,':','Color',gray,'HandleVisibility','off');
xlim([1 31]); xlabel('位置（mm）','FontName','SimSun'); ylabel('第二轮减第一轮（A）','FontName','SimSun');
ttl('(b) 逐位置差值');
savePlot(f, out, 3);

% ================= Fig 04 =================
f = canvas1(colors, 540); tiledlayout(2,1,'Padding','compact','TileSpacing','compact');
nexttile; plot(x, k*mean(positive,2), '-', 'LineWidth', 1.15);
plot(x, k*mean(negative,2), '--', 'LineWidth', 1.15);
plot(x, k*mean(curves,2), '-.', 'LineWidth', 1.35);
xlim([1 31]); ylabel('空载电流（A）','FontName','SimSun'); ttl('(a) 到位方向与双向半和');
lg({'正向到位','反向到位','双向半和'}, 'northwest');
nexttile; plot(x, k*mean(positive-negative,2)/2, 'LineWidth', 1.15);
xlim([1 31]); xlabel('位置（mm）','FontName','SimSun'); ylabel('方向半差（A）','FontName','SimSun');
ttl('(b) 正向减反向的半差');
savePlot(f, out, 4);

% ================= Fig 05 =================
nodes = sortrows(bc("C_shared_nodes"),'position_mm'); q = nodes.position_mm;
cvLabels = {'静态保持','恒速 2 mm/s','恒速 10 mm/s','恒速 40 mm/s'}; speeds = [2 10 40];
f = canvas1(colors, 485);
static_ip = interp1(x, N.current_raw, q);
plot(q, k*static_ip, '-', 'LineWidth', 1.5);
for j = 1:3
    z = T(T.phase=="C" & T.speed==speeds(j),:);
    [g,xg] = findgroups(z.position);
    y = splitapply(@mean, z.ip, g);
    [~,idx] = ismember(q, xg);
    plot(q, k*y(idx), styles{j+1}, 'LineWidth', 1.25);
end
xlim(q([1 end])); xlabel('位置（mm）','FontName','SimSun'); ylabel('双向中心电流（A）','FontName','SimSun');
lg(cvLabels, 'northwest');
savePlot(f, out, 5);

% ================= Fig 06 =================
cv = bc("model_scores");
sp0 = [0 2 10 40]; groups = {'静态保持','恒速 2 mm/s','恒速 10 mm/s','恒速 40 mm/s'};
modelColors = [blue; green; orange; violet];
f = canvas2(435); tiledlayout(1,1,'Padding','compact','TileSpacing','compact');
nexttile; values = zeros(4,5);
for i = 1:4
    rows = cv.speed_0_is_B==sp0(i);
    ids = cv.model_1to5(rows); values(i,ids) = k * cv.RMSE_raw(rows).';
end
bars = barh(1:4, values(:,2:5), .8); paint(bars, modelColors);
set(gca,'YDir','reverse','YTick',1:4,'YTickLabel',groups,'YGrid','off');
xlim([0 ceil(max(values(:,2:5),[],'all')/0.005)*0.005]);
title('均方根误差','FontName','SimSun','FontWeight','normal','FontSize',12);
xlabel('电流误差（A）','FontName','SimSun');
text(.025,.965,sprintf('常值模型（A）   %.4f / %.4f / %.4f / %.4f', values(:,1)), ...
    'Units','normalized','VerticalAlignment','top','FontName','SimSun','FontSize',10);
ylim([.03 4.55]);
key = legend(bars,{'线性','二次','分段线性','PCHIP'},'FontName','SimSun','Box','off','NumColumns',4);
key.Layout.Tile = 'south';
savePlot(f, out, 6);

% ================= Fig 07 =================
P = d1("center_predictions"); M = d1("full_metrics");
P = P(isfinite(P.B_raw) & isfinite(P.current_raw),:);
lower = 0.1*floor(k*min([N.current_raw;P.current_raw])/0.1);
upper = 0.1*ceil(k*max([N.current_raw;P.current_raw])/0.1);
f = canvas2(620); tiledlayout(2,2,'Padding','compact','TileSpacing','compact');
for j = 1:3
    if j==3, nexttile([1 2]); else, nexttile; end
    phase = "D"+j; allRows = P(P.stage==phase,:); sp = unique(allRows.speed_pulse_s);
    hh = plot(N.position_pulse/1000, k*N.current_raw, '-', 'Color', dark, 'LineWidth', 1.2);
    info = strings(1,numel(sp));
    for i = 1:numel(sp)
        z = allRows(allRows.speed_pulse_s==sp(i),:);
        m = M(M.stage==phase & M.scope=="all" & M.speed_pulse_s==sp(i),:);
        [g,xg] = findgroups(z.position_pulse/1000);
        y = k*splitapply(@mean, z.current_raw, g);
        if j < 3
            lo = k*splitapply(@min, z.current_raw, g);
            hi = k*splitapply(@max, z.current_raw, g);
            hh(i+1) = errorbar(xg, y, y-lo, hi-y, 'o', 'MarkerSize',3.5,'CapSize',3, ...
                'Color',blue,'MarkerFaceColor','w','LineWidth',.85);
            info(i) = string(sprintf('n = %d  /  RMSE %.4f A', m.n, k*m.rmse_raw));
        else
            cc = [blue; orange; green]; ls = {'--','-.',':'};
            hh(i+1) = plot(xg, y, ls{i}, 'Color', cc(i,:), 'LineWidth', 1.5);
            info(i) = string(sprintf('%g mm/s   n = %d  /  RMSE %.4f A', sp(i)/1000, m.n, k*m.rmse_raw));
        end
    end
    xlabel('位置（mm）','FontName','SimSun'); ylabel('双向中心电流（A）','FontName','SimSun');
    xlim([1 31]); ylim([lower upper]);
    titles = {'(a) 留出静态位置','(b) 同日另时段复测','(c) 留出恒速往返'};
    title(titles{j},'FontName','SimSun','FontWeight','normal','FontSize',12);
    if j<3, items = ["冻结模型", "实测均值及范围   "+info(1)]; else, items = ["冻结模型", info]; end
    legend(hh, items, 'Location','northwest','Box','off','FontName','SimSun','FontSize',9.3);
end
savePlot(f, out, 7);

% ================= Fig 08 =================
W = d1("direction_metrics");
W = W(W.model=="B" & W.scope=="all",:);
cap = ceil(k*max(abs(W.mean_error_raw))/0.01)*0.01;
f = canvas1(colors, 430); tiledlayout(1,2,'Padding','compact','TileSpacing','compact');
for j = 1:2
    nexttile;
    for i = 1:2
        z = sortrows(W(W.stage=="D"+j & W.direction==3-2*i,:),'window');
        plot(1:4, k*z.mean_error_raw, [styles{i} marks{i}], 'LineWidth', 1.3, 'MarkerSize', 5);
    end
    xlim([.8 4.2]); ylim([-cap cap]); xticks(1:4); yline(0,':','Color',gray,'HandleVisibility','off');
    xlabel('保持窗口（s）','FontName','SimSun'); ylabel('方向平均残差（A）','FontName','SimSun');
    titles = {'(a) 留出静态位置','(b) 同日另时段复测'}; ttl(titles{j});
    lg({'正向到位','反向到位'}, 'southwest');
end
savePlot(f, out, 8);

% ================= Fig 09 =================
F = readt(fullfile(s2,'results','a1','Z-A1_20261125-112511_825_34600_fits.csv'));
z = F(F.session_id=="Z-A1_20261125-111250_763_46824" & F.pair_id==1 & F.window_ms==21,:);
f = canvas2(350); tiledlayout(1,2,'Padding','compact','TileSpacing','compact');
ax1 = nexttile; ax2 = nexttile;
c_pair = [blue; orange]; idx_r = 0;
for role = ["accel","decel"]
    idx_r = idx_r + 1;
    r = z(z.role==role,:); raw = readt(fullfile(s2,'data','raw',r.run_id+'.csv'));
    meta = fileread(fullfile(s2,'manifest',r.run_id+'.txt'));
    tick = str2double(regexp(meta,'core_period_ns=(\d+)','tokens','once'));
    t = mod(raw.card_tick_raw-raw.card_tick_raw(1),2^32)*tick/1e6 - r.crossing_since_first_frame_ms;
    use = abs(t)<=20; plot(ax1, t(use), raw.encoder_position_raw(use)-15976, 'Color', c_pair(idx_r,:), 'LineWidth', 1.35);
    use = abs(t)<=6;  plot(ax2, t(use), k*raw.current_feedback_raw(use), 'Color', c_pair(idx_r,:), 'LineWidth', 1.2);
end
xline(ax1,0,':','Color',gray,'HandleVisibility','off');
xline(ax2,[-2.5 2.5],':','Color',gray,'HandleVisibility','off');
xlabel(ax1,'相对过点时间（ms）','FontName','SimSun'); xlabel(ax2,'相对过点时间（ms）','FontName','SimSun');
ylabel(ax1,'相对评价位置的位移（脉冲）','FontName','SimSun'); ylabel(ax2,'反馈电流（A）','FontName','SimSun');
legend(ax1,'加速轨迹','减速轨迹','Location','northwest','Box','off','FontName','SimSun');
legend(ax2,'加速轨迹','减速轨迹','Location','northwest','Box','off','FontName','SimSun');
savePlot(f, out, 9);

% ================= Fig 10 =================
b_fn = @(name) readt(fullfile(s2,'results','b','Z-BP_20261125-195157_221_35296_'+name+'.csv'));
Pb = b_fn("pairs"); Pb = Pb(Pb.valid==1,:);
f = canvas2(360); tiledlayout(1,2,'Padding','compact','TileSpacing','compact');
for j = 1:2
    nexttile; v_list = [16000 20000]; z = Pb(Pb.nominal_v_pulse_s==v_list(j),:);
    acc = unique(z.nominal_A_pulse_s2); cc = [blue; orange];
    scatter(z.delta_a_pulse_s2/1e6, k*z.delta_I_corr_raw, 24, cc(j,:), 'filled', 'MarkerFaceAlpha', .32);
    mx = arrayfun(@(n) mean(z.delta_a_pulse_s2(z.nominal_A_pulse_s2==n)), acc)/1e6;
    my = arrayfun(@(n) mean(z.delta_I_corr_raw(z.nominal_A_pulse_s2==n)), acc)*k;
    plot(mx, my, '-o', 'Color', cc(j,:), 'LineWidth', 1.6, 'MarkerFaceColor', 'w');
    q = [.56 1.32]; plot(q, q*1e6*3.0306147541113107e-5*k, ':', 'Color', dark, 'LineWidth', 1.3);
    xlim(q); ylim([0 0.060]); titles = ["16,000 脉冲/s","20,000 脉冲/s"];
    title(titles(j),'FontName','SimSun','FontWeight','normal','FontSize',12);
    xlabel('实测加速度差（10^6 脉冲/s²）','FontName','SimSun'); ylabel('修正电流差（A）','FontName','SimSun');
    legend('逐对数据','各档均值','中段模型','Location','northwest','Box','off','FontName','SimSun','FontSize',9);
end
savePlot(f, out, 10);

% ================= Fig 11 =================
V = b_fn("acceleration_validation");
V = V(V.method=="leave_tier_out" & V.training_scope=="pooled",:);
tiers = unique(V.held_out_acc_pulse_s2);
values = zeros(numel(tiers),2,2);
for j = 1:2
    sp = [16000 20000];
    z = sortrows(V(V.speed_pulse_s==sp(j),:),'held_out_acc_pulse_s2');
    values(:,j,1) = k*z.bias_raw;
    values(:,j,2) = k*z.rmse_raw;
end
f = canvas2(430); tiledlayout(1,2,'Padding','compact','TileSpacing','compact');
for j = 1:2
    nexttile; hh = barh(1:numel(tiers), values(:,:,j), .78);
    paint(hh, [blue; orange]);
    set(gca,'YDir','reverse','YTick',1:numel(tiers),'YTickLabel',string(tiers/1000),'YGrid','off');
    ylabel('留出加速度档（千脉冲/s²）','FontName','SimSun');
    if j==1
        xline(0,':','Color',dark); xline([-0.0048 0.0048],'--','Color',dark);
        xlim([-0.0125 0.0125]); title('(a) 平均预测偏差','FontName','SimSun','FontWeight','normal','FontSize',12);
        xlabel('实测减预测（A）','FontName','SimSun');
        key = legend(hh,{'16,000 脉冲/s','20,000 脉冲/s'},'Box','off','NumColumns',2,'FontName','SimSun');
    else
        xline(0.0072,'--','Color',dark); xlim([0 0.0125]);
        title('(b) 预测 RMSE','FontName','SimSun','FontWeight','normal','FontSize',12);
        xlabel('均方根误差（A）','FontName','SimSun');
    end
end
key.Layout.Tile = 'south';
savePlot(f, out, 11);

% ================= Fig 12 =================
prefix = fullfile(s2,'results','d','Z-DP_20261126-095126_343_29884');
Pd = readt(prefix+"_pairs.csv"); Pd = sortrows(Pd(Pd.valid==1,:),'planned_pair_id');
Sd = jsondecode(fileread(prefix+"_summary.json"));
actual = k*Pd.delta_I_corr_raw; prediction = k*Pd.predicted_raw; residual = actual - prediction;
f = canvas2(460); tiledlayout(2,2,'Padding','compact','TileSpacing','compact');
nexttile(1); pairs = 1:5;
hh = bar(pairs, [actual, prediction], .78); paint(hh, [blue; orange]);
xlim([.5 5.5]); ylim([0 0.043]); xticks(pairs);
ylabel('修正电流差（A）','FontName','SimSun');
title('(a) 独立运动对','FontName','SimSun','FontWeight','normal','FontSize',12);
legend(hh,{'实测','冻结模型预测'},'Location','northoutside','Orientation','horizontal','Box','off','FontName','SimSun');
nexttile(3); hh = bar(pairs, residual, .54); paint(hh, blue);
yline(0,':','Color',dark); xlim([.5 5.5]); ylim([-0.0085 0.0008]); xticks(pairs);
for i = pairs
    text(i, residual(i)-0.00035, sprintf('%.4f', residual(i)), ...
        'HorizontalAlignment','center','VerticalAlignment','top','FontSize',9.5);
end
xlabel('独立运动对','FontName','SimSun'); ylabel('残差（A）','FontName','SimSun');
title('(b) 实测减预测','FontName','SimSun','FontWeight','normal','FontSize',12);
nexttile(2,[2 1]); value = k*[Sd.rmse Sd.baselineRmse abs(Sd.bias)];
limits = k*[Sd.limits.rmse Sd.limits.absBias];
yv = [1 2 3.1]; cc = [blue; orange; blue];
for i = 1:3
    plot([0 value(i)], [yv(i) yv(i)], '-', 'Color', cc(i,:), 'LineWidth', 2);
    plot(value(i), yv(i), 'o', 'MarkerFaceColor', cc(i,:), 'Color', cc(i,:), 'MarkerSize', 6);
    text(value(i)+0.0007, yv(i), sprintf('%.4f', value(i)), 'FontSize', 10.5);
end
plot(limits(1)*[1 1],[.57 2.42],'--','Color',dark);
plot(limits(2)*[1 1],[2.79 3.50],'--','Color',dark);
text(limits(1)+0.0006, .56, sprintf('RMSE 上限 %.4f', limits(1)), 'FontName','SimSun','FontSize',10);
text(limits(2)+0.0006, 3.52, sprintf('绝对偏差上限 %.4f', limits(2)), 'FontName','SimSun','FontSize',10);
set(gca,'YDir','reverse','YTick',yv,'YTickLabel',{'冻结模型 RMSE','零惯性基线 RMSE','绝对平均偏差'},'YGrid','off');
xlim([0 0.037]); ylim([.32 3.78]);
title('(c) 模型对比与协议验收','FontName','SimSun','FontWeight','normal','FontSize',12);
xlabel('评价指标（A）','FontName','SimSun');
savePlot(f, out, 12);

% ================= Figs 13-17 (Steady-State Friction) =================
fid = 'Z-AF-20261126-03';
ffolder = fullfile(s3,'results','formal_a',fid);
pf = readt(fullfile(ffolder,'pairs.csv'));
zf = readt(fullfile(ffolder,'profiles.csv'));
models = jsondecode(fileread(fullfile(s3,'manifest','formal_a',fid,'models_frozen.json')));
c2 = [blue; orange];

% Fig 13
pair = pf(pf.pair=="R1-V20000",:);
rawf = readt(fullfile(s3,'data','raw',pair.session+".csv"));
f = canvas2(500); tiledlayout(2,1,'Padding','compact','TileSpacing','compact');
units = {'重建速度（脉冲/s）','反馈电流（A）'};
for kk = 1:2
    a = nexttile;
    for j = 1:2
        dd = 3-2*j;
        r = rawf(rawf.speed_mm_s==20 & rawf.direction==dd & rawf.stage=="scan" & rawf.valid==1,:);
        t = r.t_s - r.t_s(1);
        y = k * r.current_fb_raw;
        if kk==1
            y = nan(size(t));
            for i = 1:numel(t)
                lo = find(t<=t(i)-.05,1,'last'); hi = find(t>=t(i)+.05,1,'first');
                if ~isempty(lo) && ~isempty(hi), y(i) = 1000*(r.x_mm(hi)-r.x_mm(lo))/(t(hi)-t(lo)); end
            end
        end
        lbl = '正向'; if j==2, lbl = '反向'; end
        plot(a, t, y, 'Color', c2(j,:), 'LineWidth', 1.2, 'DisplayName', lbl);
        mask = r.x_mm>=10 & r.x_mm<=22;
        plot(a, t(mask), y(mask), 'Color', c2(j,:), 'LineWidth', 2.7, 'HandleVisibility', 'off');
    end
    ylabel(a, units{kk}, 'FontName','SimSun');
    if kk==1, legend(a,'Location','best','Box','off','FontName','SimSun'); else, xlabel(a,'相对采样时间（s）','FontName','SimSun'); end
end
savePlot(f, out, 13);

% Fig 14
f = canvas2(500); tiledlayout(2,1,'Padding','compact','TileSpacing','compact');
vv = [2000 10000 40000]; cc = [blue; gray; orange]; ls = {'-','--','-.'};
for j = 1:2
    yp = 'positive_raw'; hd = '(a) 正向'; if j==2, yp = 'negative_raw'; hd = '(b) 反向'; end
    a = nexttile; title(a, hd, 'FontName','SimSun','FontWeight','normal','FontSize',12);
    for kk = 1:3
        M = zeros(49,5);
        for n = 1:5
            q = sortrows(zf(zf.speed==vv(kk) & zf.round==n,:),'position_pulse');
            M(:,n) = k * q.(yp);
        end
        xp = q.position_pulse;
        fill(a, [xp;flipud(xp)], [min(M,[],2);flipud(max(M,[],2))], cc(kk,:), 'FaceAlpha',.08,'EdgeColor','none','HandleVisibility','off');
        plot(a, xp, mean(M,2), ls{kk}, 'Color', cc(kk,:), 'LineWidth', 1.5, 'DisplayName', string(vv(kk))+" 脉冲/s");
    end
    xlim(a,[10000 22000]); ylabel(a,'摩擦残差（A）','FontName','SimSun');
    if j==1, legend(a,'Location','best','Box','off','FontName','SimSun'); else, xlabel(a,'位置（脉冲）','FontName','SimSun'); end
end
savePlot(f, out, 14);

% Fig 15
f = canvas2(410); tiledlayout(1,1,'Padding','compact','TileSpacing','compact');
a = nexttile;
v = unique(pf.speed); M = zeros(numel(v),5);
for n = 1:5
    q = sortrows(pf(pf.round==n,:),'speed');
    M(:,n) = k * q.half_diff_raw;
    c = blue*.36 + .64; lbl = '第 1～4 轮';
    if n==5, c = orange; lbl = '第 5 轮'; end
    hh = plot(a, v, M(:,n), '-o', 'Color', c, 'MarkerSize', 3, 'LineWidth', 1, 'DisplayName', lbl);
    if n>1 && n<5, hh.HandleVisibility = 'off'; end
end
plot(a, v, mean(M,2), 'k-', 'LineWidth', 2, 'DisplayName', '五轮均值');
xlabel(a,'指令速度幅值（脉冲/s）','FontName','SimSun'); ylabel(a,'双向半差（A）','FontName','SimSun');
legend(a,'Location','best','Box','off','FontName','SimSun');
savePlot(f, out, 15);

% Fig 16 & Fig 17
fnames = fieldnames(models.models.F1);
for validation = [false true]
    if ~validation
        f = canvas2(430); tiledlayout(1,2,'Padding','compact','TileSpacing','compact');
    else
        f = canvas2(560); tiledlayout(2,2,'Padding','compact','TileSpacing','compact');
    end
    for j = 1:2
        hd = '(a) 正向'; vf = 'positive_velocity_pulse_s'; yf = 'positive_raw';
        if j==2, hd = '(b) 反向'; vf = 'negative_velocity_pulse_s'; yf = 'negative_raw'; end
        if ~validation, a = nexttile; else, a = nexttile(j); end
        title(a, hd, 'FontName','SimSun','FontWeight','normal','FontSize',12);
        ylabel(a,'摩擦电流（A）','FontName','SimSun');
        sp_name = "development"; if validation, sp_name = "independent_session"; end
        q = zf(zf.split==sp_name,:);
        [G,~] = findgroups(q.speed);
        speed = splitapply(@mean, abs(q.(vf)), G);
        y = splitapply(@mean, k*q.(yf), G);
        if validation
            plot(a, speed, y, '-o', 'Color', blue, 'MarkerSize', 3.5, 'LineWidth', 1.3, 'DisplayName', '实测位置均值');
        else
            for rn = 1:4
                rows = q(q.round==rn,:); gr = findgroups(rows.speed);
                rs = splitapply(@mean, abs(rows.(vf)), gr);
                rc = splitapply(@mean, k*rows.(yf), gr);
                ln = plot(a, rs, rc, '-', 'Color', [.56 .73 .84], 'LineWidth', .85, 'DisplayName', '各轮均值');
                if rn>1, ln.HandleVisibility = 'off'; end
            end
            plot(a, speed, y, 'o-', 'Color', blue, 'MarkerSize', 3.5, 'LineWidth', 1.5, 'DisplayName', '四轮均值');
        end
        branch = fnames{j};
        for m = 0:1
            vline = linspace(min(speed), max(speed), 150);
            coeff = models.models.(sprintf('F%d',m)).(branch);
            ls_m = ':'; c_m = gray; if m==1, ls_m = '--'; c_m = orange; end
            plot(a, vline, k*(coeff(1)+coeff(2)*vline/1000), ls_m, 'Color', c_m, 'LineWidth', 1.6, 'DisplayName', sprintf('F%d',m));
        end
        xlim(a,[1000 41000]); if j==1, legend(a,'Location','best','Box','off','FontName','SimSun'); end
        if ~validation
            xlabel(a,'实测速度幅值（脉冲/s）','FontName','SimSun');
        else
            b = nexttile(j+2);
            yline(b, 0, ':', 'Color', [.45 .45 .45], 'HandleVisibility', 'off');
            for m = 0:1
                coeff = models.models.(sprintf('F%d',m)).(branch);
                err = y - k*(coeff(1)+coeff(2)*speed/1000);
                ls_m = ':o'; c_m = gray; if m==1, ls_m = '--s'; c_m = orange; end
                plot(b, speed, err, ls_m, 'Color', c_m, 'LineWidth', 1.4, 'MarkerSize', 3, 'DisplayName', sprintf('F%d',m));
            end
            xlim(b,[1000 41000]); xlabel(b,'实测速度幅值（脉冲/s）','FontName','SimSun');
            ylabel(b,'平均误差（A）','FontName','SimSun');
            if j==1, legend(b,'Location','best','Box','off','FontName','SimSun'); end
        end
    end
    if ~validation, savePlot(f, out, 16); else, savePlot(f, out, 17); end
end

disp('ALL_FIGS_01_17_DONE');
end

function t = readt(p)
t = readtable(p, 'TextType', 'string');
end

function f = canvas1(colors, h)
f = figure('Visible','off','Color','w','Position',[80 70 960 h], ...
    'DefaultAxesFontName','Times New Roman','DefaultAxesFontSize',12, ...
    'DefaultTextFontName','SimSun','DefaultAxesColor','w', ...
    'DefaultAxesBox','on','DefaultAxesTickDir','in','DefaultAxesXGrid','on', ...
    'DefaultAxesYGrid','on','DefaultAxesGridAlpha',.16,'DefaultAxesLineWidth',.7, ...
    'DefaultAxesNextPlot','add','DefaultAxesColorOrder',colors);
end

function f = canvas2(h)
f = figure('Visible','off','Color','w','Position',[80 60 990 h], ...
    'DefaultAxesColor','w','DefaultAxesFontName','Times New Roman', ...
    'DefaultAxesFontSize',11,'DefaultTextFontName','Times New Roman', ...
    'DefaultAxesBox','on','DefaultAxesTickDir','in','DefaultAxesLineWidth',.75, ...
    'DefaultAxesXGrid','on','DefaultAxesYGrid','on','DefaultAxesGridAlpha',.13, ...
    'DefaultAxesNextPlot','add');
end

function ttl(s)
title(s,'FontName','SimSun','FontWeight','normal');
end

function h = lg(items, placement)
h = legend(items,'Location',placement,'Box','off','FontName','SimSun','FontSize',10);
end

function paint(bars, colors)
for j = 1:numel(bars)
    bars(j).FaceColor = colors(j,:);
    bars(j).EdgeColor = .74*colors(j,:);
    bars(j).LineWidth = .6;
end
end

function savePlot(f, out, n)
stem = fullfile(out, sprintf('图%02d', n));
savefig(f, [stem '.fig']);
exportgraphics(f, [stem '.svg'], 'ContentType', 'vector');
exportgraphics(f, [stem '.png'], 'Resolution', 400);
close(f);
end
