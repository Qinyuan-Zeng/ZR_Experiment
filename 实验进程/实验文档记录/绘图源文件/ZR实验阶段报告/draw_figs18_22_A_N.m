function draw_figs18_22_A_N()
% Generate Figs 18-22 of ZR实验_第一阶段.docx in unified A and N (4.87 N/A) units.
% All data come from archived experimental results.
% Outputs: .fig, .svg, and 400 dpi .png in ZR实验阶段报告/final_A_N/

here = fileparts(mfilename('fullpath'));
root = fileparts(fileparts(fileparts(fileparts(here))));
out  = fullfile(root, '实验进程', '实验文档记录', 'ZR实验阶段报告', 'final_A_N');
dat  = fullfile(here, 'data_for_figs18_22');
if ~isfolder(out), mkdir(out); end

k_A   = 0.0012; % A / raw
k_N_A = 4.87;   % N / A (from 0.00584 N/raw preliminary static calibration)

c_blue  = [0.000 0.447 0.741];
c_red   = [0.851 0.325 0.098];
c_gray  = [0.350 0.350 0.350];
c_lgray = [0.680 0.700 0.720];
c_amber = [0.929 0.694 0.125];
c_green = [0.150 0.470 0.340];

% =========================================================
% Fig 18: 早期残差模型失配分析与同位置配对诊断（1x2）
% =========================================================
f = canvas(1040, 420);
tlo = tiledlayout(f, 1, 2, 'Padding', 'compact', 'TileSpacing', 'compact');

% (a) Early two approaches independent evaluation: Pure NN (E02) vs Segmented NN+SPL (APP-02 S1)
ax1 = nexttile(tlo); hold(ax1, 'on');
rmse_v = [11.95, 23.63, 16.37, 20.89] * k_A;
p95_v  = [21.89, 60.05, 31.77, 35.01] * k_A;
b1 = bar(ax1, [rmse_v; p95_v]', 'grouped', 'EdgeColor', 'none');
b1(1).FaceColor = c_blue; b1(2).FaceColor = c_red;
for i = 1:4
    text(ax1, i-0.16, rmse_v(i)+0.0020, sprintf('%.4f', rmse_v(i)), ...
        'HorizontalAlignment','center','FontName','Times New Roman','FontSize',8.6,'FontWeight','bold','Color',c_blue);
    text(ax1, i+0.16, p95_v(i)+0.0020, sprintf('%.4f', p95_v(i)), ...
        'HorizontalAlignment','center','FontName','Times New Roman','FontSize',8.6,'FontWeight','bold','Color',c_red);
end
setup_ax(ax1);
set(ax1, 'XTick', 1:4, 'XTickLabel', {'NN 加载', 'NN 保持', '分段 加载', '分段 保持'}, 'XGrid', 'off');
ax1.XAxis.FontName = 'SimSun';
ylim(ax1, [0 0.088]);
ylabel(ax1, '预测电流误差（A）', 'FontName', 'SimSun', 'FontSize', 11.5);
title(ax1, '(a) 早期两代方案独立验证误差', 'FontName', 'SimSun', 'FontWeight', 'normal', 'FontSize', 12);
legend(ax1, {'RMSE', '绝对误差 P95'}, 'Location', 'northeast', 'Box', 'off', 'FontName', 'SimSun', 'FontSize', 9.8);

% (b) Z-HOLD-PAIR-02 paired diagnostic (16.5 mm positive)
ax2 = nexttile(tlo); hold(ax2, 'on');
meas_diff = [-10.84, -7.88, 0.07, 8.30] * k_A;
nn_diff   = [-58.73, -54.34, -56.78, -54.00] * k_A;
err_diff  = [47.89, 46.46, 56.85, 62.30] * k_A;
b2 = bar(ax2, [meas_diff; nn_diff; err_diff]', 'grouped', 'EdgeColor', 'none');
b2(1).FaceColor = c_gray; b2(2).FaceColor = c_amber; b2(3).FaceColor = c_red;
yline(ax2, 0, '-', 'Color', [0.2 0.2 0.2], 'LineWidth', 0.8, 'HandleVisibility', 'off');
setup_ax(ax2);
set(ax2, 'XTick', 1:4, 'XTickLabel', {'0–0.2 s', '0.2–1 s', '1–2 s', '2–3 s'}, 'XGrid', 'off');
ylim(ax2, [-0.095 0.115]);
xlabel(ax2, '到位后保持时间窗', 'FontName', 'SimSun', 'FontSize', 11.5);
ylabel(ax2, '连续换向减直接到位差值（A）', 'FontName', 'SimSun', 'FontSize', 11.5);
title(ax2, '(b) 16.5 mm 同位置配对诊断（正向）', 'FontName', 'SimSun', 'FontWeight', 'normal', 'FontSize', 12);
legend(ax2, {'实测真实历史差', '早期模型补偿差', '最终误差差值'}, ...
    'Location', 'northwest', 'NumColumns', 2, 'Box', 'off', 'FontName', 'SimSun', 'FontSize', 9.5);
text(ax2, 2.5, -0.085, '实测差仅约 0.013 A，旧模型误补偿约 -0.068 A', ...
    'HorizontalAlignment','center','FontName','SimSun','FontSize',9.5,'Color',[0.55 0.28 0.0]);
savePlot(f, out, 18);

% =========================================================
% Fig 19: 连续因果空载基准模型信号流与在线校准框图
% =========================================================
f = figure('Visible','off','Color','w','Position',[80 80 1020 430]);
ax = axes(f, 'Position', [0.01 0.02 0.98 0.96]);
hold(ax, 'on'); axis(ax, 'off'); xlim(ax, [0 100]); ylim(ax, [0 48]);

% Helper calls use local functions drawBox / drawArrow defined below

% Input box
drawBox(ax, 1.5, 16, 17.5, 16, sprintf('50 \\mus 同帧采集\n──────────\n编码器位置 x\n规划位置 / 速度\n反馈电流 I_{fb}'), ...
    [0.15 0.15 0.15], [0.96 0.97 0.99], 1.3, '-');

% Top branch: fused state + smooth mechanism
drawBox(ax, 24.5, 34, 21, 10.5, sprintf('融合状态估计\n规划速度 + 编码器修正\n输出平滑速度与加速度'), ...
    c_blue, [0.95 0.98 1.0], 1.2, '-');
drawBox(ax, 50.5, 34, 21, 10.5, sprintf('连续机理模型\n位置表 + 惯性项 +\n零速平滑摩擦项'), ...
    c_blue, [0.95 0.98 1.0], 1.2, '-');

% Middle branch: dynamic residual compensation
drawBox(ax, 24.5, 19, 21, 10.5, sprintf('动态记忆特征构建\n峰值速度衰减记忆\n快 / 慢松弛状态'), ...
    c_blue, [0.95 0.98 1.0], 1.2, '-');
drawBox(ax, 50.5, 19, 21, 10.5, sprintf('动态残差补偿项\n位置分段基 + 速度项 +\n衰减记忆线性回归'), ...
    c_blue, [0.95 0.98 1.0], 1.2, '-');

% Bottom branch: online bias estimation
drawBox(ax, 24.5, 3.5, 47, 10.5, sprintf('空载匀速段在线偏置估计（仅空载匀速段递推更新，下一周期生效）\n检测到减速或接触信号即锁存偏置，避免接触反力混入空载基线'), ...
    c_red, [1.0 0.97 0.95], 1.2, '--');

% Sum node
th = linspace(0, 2*pi, 60);
patch(ax, 77.5 + 2.4*cos(th), 24.2 + 2.4*sin(th), 'w', 'EdgeColor', [0.15 0.15 0.15], 'LineWidth', 1.3);
text(ax, 77.5, 24.2, '+', 'HorizontalAlignment','center','VerticalAlignment','middle', ...
    'FontName','Times New Roman','FontSize',16,'FontWeight','bold');

% Output box
drawBox(ax, 83.5, 16, 15, 16.5, sprintf('空载基准电流\nI_{0,hat}(t)\n────────\n下阶段接触力\n估计基线'), ...
    [0.10 0.35 0.18], [0.94 0.99 0.95], 1.4, '-');

% Orthogonal routing lines
% Input -> vertical bus at x=21.5
plot(ax, [19 21.5], [24 24], 'k-', 'LineWidth', 1.1);
plot(ax, [21.5 21.5], [8.75 39.25], 'k-', 'LineWidth', 1.1);
drawArrow(ax, 21.5, 39.25, 24.5, 39.25, 'k', 1.1);
drawArrow(ax, 21.5, 24.25, 24.5, 24.25, 'k', 1.1);
drawArrow(ax, 21.5, 8.75,  24.5, 8.75,  c_red, 1.1);

% Between left and right boxes
drawArrow(ax, 45.5, 39.25, 50.5, 39.25, 'k', 1.1);
drawArrow(ax, 45.5, 24.25, 50.5, 24.25, 'k', 1.1);
% Vertical link from fused state to memory
plot(ax, [35 35], [34 29.5], 'k-', 'LineWidth', 1.0);
patch(ax, 35 + [0 -0.45 0.45], 29.5 + [0 1.0 1.0], 'k', 'EdgeColor','none');

% Outputs to sum node
plot(ax, [71.5 77.5], [39.25 39.25], 'k-', 'LineWidth', 1.1);
plot(ax, [77.5 77.5], [39.25 26.6],  'k-', 'LineWidth', 1.1);
patch(ax, 77.5 + [0 -0.45 0.45], 26.6 + [0 1.0 1.0], 'k', 'EdgeColor','none');

drawArrow(ax, 71.5, 24.25, 75.1, 24.25, 'k', 1.1);

plot(ax, [71.5 77.5], [8.75 8.75], '-', 'Color', c_red, 'LineWidth', 1.1);
plot(ax, [77.5 77.5], [8.75 21.8], '-', 'Color', c_red, 'LineWidth', 1.1);
patch(ax, 77.5 + [0 -0.45 0.45], 21.8 + [0 -1.0 -1.0], c_red, 'EdgeColor','none');

% Sum -> output
drawArrow(ax, 79.9, 24.25, 83.5, 24.25, 'k', 1.2);
savePlot(f, out, 19);

% =========================================================
% Fig 20: 跨日开发验证（S5/D1, 40条）四模型消融对比
% =========================================================
f = canvas(960, 420);
ax = axes(f); hold(ax, 'on');
r0_v     = [42.84, 40.83, 68.67, 60.20] * k_A;
r1_old_v = [54.15, 19.09,  6.45,  8.41] * k_A;
v2_noa_v = [27.44, 12.90,  9.35, 11.23] * k_A;
v2_frz_v = [27.85, 11.40,  6.75,  7.91] * k_A;
M20 = [r0_v; r1_old_v; v2_noa_v; v2_frz_v]';
b = bar(ax, M20, 'grouped', 'EdgeColor', 'none');
b(1).FaceColor = c_gray; b(2).FaceColor = c_red; b(3).FaceColor = c_amber; b(4).FaceColor = c_blue;
for i = 1:4
    y_lbl = max(M20(i,3), M20(i,4)) + 0.0025;
    text(ax, i+0.27, y_lbl, sprintf('%.4f A', M20(i,4)), ...
        'HorizontalAlignment','center','FontName','Times New Roman','FontSize',9.2,'FontWeight','bold','Color',c_blue);
end
setup_ax(ax);
set(ax, 'XTick', 1:4, 'XTickLabel', {'启动前 50 ms', '全加载阶段', '到位 0–0.2 s', '核心保持 0.2–2 s'}, 'XGrid', 'off');
ax.XAxis.FontName = 'SimSun';
ylim(ax, [0 0.105]);
ylabel(ax, '跨日验证 RMSE（A）', 'FontName', 'SimSun', 'FontSize', 11.5);
yyaxis(ax, 'right');
ylim(ax, [0 0.105 * k_N_A]);
ylabel(ax, '等效推力误差（N）', 'FontName', 'SimSun', 'FontSize', 11.5, 'Color', [0.15 0.15 0.15]);
ax.YAxis(2).Color = [0.15 0.15 0.15];
yyaxis(ax, 'left');
legend(ax, {'纯机理基线', '原残差结构', '融合估速+衰减记忆（无偏置估计）', '完整模型（含在线偏置估计）'}, ...
    'Location', 'north', 'NumColumns', 2, 'Box', 'off', 'FontName', 'SimSun', 'FontSize', 9.8);
savePlot(f, out, 20);

% =========================================================
% Fig 21: 独立盲测（D2 与 E 正向）三模型分阶段误差对比（1x2）
% =========================================================
f = canvas(1040, 430);
tlo = tiledlayout(f, 1, 2, 'Padding', 'compact', 'TileSpacing', 'compact');

% Data in A: [Loading, Arrival, Hold]
d2_r0  = [38.00, 67.10, 55.74] * k_A;
d2_noa = [11.90,  6.26,  8.11] * k_A;
d2_c0  = [10.79,  5.77,  7.66] * k_A;

ep_r0  = [29.11, 67.71, 58.60] * k_A;
ep_noa = [11.50,  6.02,  7.86] * k_A;
ep_c0  = [11.28,  5.75,  8.02] * k_A;

panels = {
    struct('title','(a) D2 代表工况（40 条）',       'M',[d2_r0; d2_noa; d2_c0]'), ...
    struct('title','(b) E 压装正向未见工况（37 条）', 'M',[ep_r0; ep_noa; ep_c0]')
};

for p = 1:2
    ax = nexttile(tlo); hold(ax, 'on');
    Mp = panels{p}.M;
    bb = bar(ax, Mp, 'grouped', 'EdgeColor', 'none');
    bb(1).FaceColor = c_gray; bb(2).FaceColor = c_amber; bb(3).FaceColor = c_blue;
    for i = 1:3
        drop = (1 - Mp(i,3)/Mp(i,1)) * 100;
        text(ax, i+0.23, Mp(i,3)+0.0028, sprintf('%.4f A\n(-%.0f%%)', Mp(i,3), drop), ...
            'HorizontalAlignment','center','VerticalAlignment','bottom', ...
            'FontName','Times New Roman','FontSize',8.8,'FontWeight','bold','Color',c_blue);
    end
    setup_ax(ax);
    set(ax, 'XTick', 1:3, 'XTickLabel', {'全加载阶段', '到位 0–0.2 s', '核心保持 0.2–2 s'}, 'XGrid', 'off');
    ax.XAxis.FontName = 'SimSun';
    ylim(ax, [0 0.095]);
    if p == 1
        ylabel(ax, '独立盲测 RMSE（A）', 'FontName', 'SimSun', 'FontSize', 11.5);
    end
    if p == 2
        yyaxis(ax, 'right');
        ylim(ax, [0 0.095 * k_N_A]);
        ylabel(ax, '等效推力误差（N）', 'FontName', 'SimSun', 'FontSize', 11.5, 'Color', [0.15 0.15 0.15]);
        ax.YAxis(2).Color = [0.15 0.15 0.15];
        yyaxis(ax, 'left');
    end
    title(ax, panels{p}.title, 'FontName', 'SimSun', 'FontWeight', 'normal', 'FontSize', 12);
    if p == 1
        lgd = legend(bb, {'纯机理基线', '改进模型（无在线偏置估计）', '冻结完整模型'}, ...
            'Box', 'off', 'NumColumns', 3, 'FontName', 'SimSun', 'FontSize', 10);
        lgd.Layout.Tile = 'south';
    end
end
savePlot(f, out, 21);

% =========================================================
% Fig 22: 独立盲测典型正向工况全过程波形贴合与残差（2x2）
% =========================================================
w_d2 = readtable(fullfile(dat, 'fig22_wave_d2.csv'));
w_ed = readtable(fullfile(dat, 'fig22_wave_edual.csv'));
waves = {w_d2, w_ed};
wtitles = {
    '(a) D2 单速工况（15 mm/s → 16.5 mm）', ...
    '(b) E 未见双速软着陆（17.5→5 mm/s → 16.0 mm）'
};
wstats = {
    '核心保持 RMSE = 0.0054 A（约 0.026 N）', ...
    '核心保持 RMSE = 0.0046 A（约 0.022 N）'
};

f = canvas(1060, 560);
tlo = tiledlayout(f, 2, 2, 'Padding', 'compact', 'TileSpacing', 'compact');

for p = 1:2
    w = waves{p};
    idx_arr = find(w.arrival_age_s >= 0, 1, 'first');
    t_arr = w.t_s(idx_arr);
    tmax = min(max(w.t_s), t_arr + 2.5);
    m = w.t_s <= tmax;
    t = w.t_s(m);

    % Top row: current tracking
    ax1 = nexttile(tlo, p); hold(ax1, 'on');
    ylo = min([w.meas_A(m); w.r0_A(m); w.c0_A(m)]) - 0.03;
    yhi = max([w.meas_A(m); w.r0_A(m); w.c0_A(m)]) + 0.04;
    patch(ax1, [t_arr tmax tmax t_arr], [ylo ylo yhi yhi], [0.93 0.96 1.0], 'EdgeColor', 'none', 'HandleVisibility', 'off');
    h1 = plot(ax1, t, w.meas_A(m), '-', 'Color', c_lgray, 'LineWidth', 1.3, 'DisplayName', '实测反馈电流');
    h2 = plot(ax1, t, w.r0_A(m),   ':', 'Color', c_gray,  'LineWidth', 1.4, 'DisplayName', '纯机理预测');
    h3 = plot(ax1, t, w.c0_A(m),   '-', 'Color', c_blue,  'LineWidth', 1.7, 'DisplayName', '冻结完整模型');
    xline(ax1, t_arr, '--', 'Color', [0.4 0.5 0.65], 'LineWidth', 0.9, 'HandleVisibility', 'off');
    text(ax1, t_arr + 0.06, ylo + 0.035, '到位保持段', 'FontName', 'SimSun', 'FontSize', 9.2, 'Color', [0.2 0.35 0.55]);
    setup_ax(ax1);
    xlim(ax1, [0 tmax]); ylim(ax1, [ylo yhi]);
    if p == 1, ylabel(ax1, '空载电流（A）', 'FontName', 'SimSun', 'FontSize', 11.5); end
    title(ax1, wtitles{p}, 'FontName', 'SimSun', 'FontWeight', 'normal', 'FontSize', 11.8);
    if p == 1
        legend(ax1, [h1 h2 h3], 'Location', 'northeast', 'Box', 'off', 'FontName', 'SimSun', 'FontSize', 9.2);
    end

    % Bottom row: residual
    ax2 = nexttile(tlo, p+2); hold(ax2, 'on');
    patch(ax2, [t_arr tmax tmax t_arr], [-0.055 -0.055 0.055 0.055], [0.93 0.96 1.0], 'EdgeColor', 'none', 'HandleVisibility', 'off');
    plot(ax2, t, w.res_A(m), '-', 'Color', c_blue, 'LineWidth', 1.2);
    yline(ax2, 0, ':', 'Color', c_gray, 'LineWidth', 0.9, 'HandleVisibility', 'off');
    xline(ax2, t_arr, '--', 'Color', [0.4 0.5 0.65], 'LineWidth', 0.9, 'HandleVisibility', 'off');
    setup_ax(ax2);
    xlim(ax2, [0 tmax]); ylim(ax2, [-0.055 0.055]);
    xlabel(ax2, '试次时间（s）', 'FontName', 'SimSun', 'FontSize', 11.5);
    if p == 1, ylabel(ax2, '预测残差（A）', 'FontName', 'SimSun', 'FontSize', 11.5); end
    if p == 2
        yyaxis(ax2, 'right');
        xlim(ax2, [0 tmax]);
        ylim(ax2, [-0.055*k_N_A 0.055*k_N_A]);
        ylabel(ax2, '等效推力残差（N）', 'FontName', 'SimSun', 'FontSize', 11.5, 'Color', [0.15 0.15 0.15]);
        ax2.YAxis(2).Color = [0.15 0.15 0.15];
        yyaxis(ax2, 'left');
        xlim(ax2, [0 tmax]);
    end
    text(ax2, t_arr + 0.08, 0.042, wstats{p}, 'FontName', 'SimSun', 'FontSize', 9.3, ...
        'BackgroundColor', [1 1 1], 'EdgeColor', c_blue, 'LineWidth', 0.6, 'Margin', 3);
end
savePlot(f, out, 22);

disp('ALL_FIGS_18_22_DONE');
end

function f = canvas(w, h)
f = figure('Visible','off','Color','w','Position',[60 60 w h], ...
    'DefaultAxesColor','w','DefaultAxesFontName','Times New Roman', ...
    'DefaultAxesFontSize',10.8,'DefaultTextFontName','Times New Roman');
end

function setup_ax(ax)
set(ax, 'FontName', 'Times New Roman', 'FontSize', 10.5, ...
    'Box', 'on', 'LineWidth', 0.75, 'TickDir', 'in', ...
    'XGrid', 'on', 'YGrid', 'on', 'GridColor', [0.89 0.89 0.89], 'GridAlpha', 1.0, ...
    'Color', 'w', 'XColor', [0.1 0.1 0.1], 'YColor', [0.1 0.1 0.1]);
end

function savePlot(f, out, n)
stem = fullfile(out, sprintf('图%02d', n));
savefig(f, [stem '.fig']);
exportgraphics(f, [stem '.svg'], 'ContentType', 'vector');
exportgraphics(f, [stem '.png'], 'Resolution', 400);
close(f);
end

function drawBox(ax, x, y, w, h, txt, ec, fc, lw, ls)
rectangle(ax, 'Position', [x y w h], 'Curvature', 0.08, 'EdgeColor', ec, 'FaceColor', fc, 'LineWidth', lw, 'LineStyle', ls);
text(ax, x+w/2, y+h/2, txt, 'HorizontalAlignment', 'center', 'VerticalAlignment', 'middle', ...
    'FontName', 'SimSun', 'FontSize', 10.5, 'Color', [0.08 0.08 0.08]);
end

function drawArrow(ax, x1, y1, x2, y2, col, lw)
plot(ax, [x1 x2], [y1 y2], '-', 'Color', col, 'LineWidth', lw);
patch(ax, x2 + [0 -1.2 -1.2]*sign(x2-x1+1e-9), y2 + [0 0.55 -0.55], col, 'EdgeColor', 'none');
end
