function draw_ppt4_figures()
% 组会汇报4（研二上）第15-21页科研图表统一重绘脚本
% 全部使用国际单位（A, N, mm, mm/s, m/s^2, s），不含内部实验字母编号
% 样式遵循《PPT整改规范范本》第11节：白底、四边轴框、向内刻度、浅灰网格、宋体+Times New Roman

data_dir = 'C:\Users\HYB\.gemini\antigravity\brain\8151cd13-0c88-4b58-9911-3d1ebe58b5ee\scratch\ppt4_data';
out_dir  = 'e:\A_ZQY\ZR_Experiment\实验进程\实验文档记录\绘图源文件\组会汇报4';
if ~exist(out_dir, 'dir'), mkdir(out_dir); end

% Unified color palette
c_blue  = [0.000, 0.447, 0.741]; % #0072BD 冻结/改进模型（主结果）
c_red   = [0.851, 0.325, 0.098]; % #D95319 对比/旧模型/基线
c_gray  = [0.302, 0.333, 0.369]; % #4D555E 实测/纯机理/无补偿
c_lgray = [0.680, 0.700, 0.720]; % 实测背景波形
c_green = [0.467, 0.675, 0.188]; % #77AC30 辅助对比
c_amber = [0.929, 0.694, 0.125]; % #EDB120 辅助对比
c_grid  = [0.898, 0.898, 0.898]; % #E5E5E5

    function ax = setup_ax(ax, fs)
        if nargin < 2, fs = 10.5; end
        set(ax, 'FontName', 'Times New Roman', 'FontSize', fs, ...
            'Box', 'on', 'LineWidth', 0.8, 'TickDir', 'in', ...
            'XGrid', 'on', 'YGrid', 'on', 'GridColor', c_grid, 'GridAlpha', 1.0, ...
            'Color', 'w', 'XColor', [0.1 0.1 0.1], 'YColor', [0.1 0.1 0.1]);
    end

    function save_fig(fig, name)
        exportgraphics(fig, fullfile(out_dir, [name '.png']), 'Resolution', 400, 'BackgroundColor', 'white');
        savefig(fig, fullfile(out_dir, [name '.fig']));
        close(fig);
    end

% =========================================================
% Fig 15a: 位置相关空载电流基准曲线与未见位置独立验证
% =========================================================
t_curve = readtable(fullfile(data_dir, 's1_model_curve.csv'));
t_pts   = readtable(fullfile(data_dir, 's1_unseen_pts.csv'));

fig = figure('Visible', 'off', 'Units', 'inches', 'Position', [1 1 6.6 3.25], 'Color', 'w');
ax = axes(fig); hold(ax, 'on');
plot(ax, t_curve.pos_mm, t_curve.curr_A, '-', 'Color', c_blue, 'LineWidth', 1.8, 'DisplayName', '冻结位置基准表（301节点）');
% Range bars for unseen validation points
for k = 1:height(t_pts)
    plot(ax, [t_pts.pos_mm(k) t_pts.pos_mm(k)], [t_pts.curr_min_A(k) t_pts.curr_max_A(k)], ...
        '-', 'Color', c_red, 'LineWidth', 1.1, 'HandleVisibility', 'off');
end
plot(ax, t_pts.pos_mm, t_pts.curr_mean_A, 'o', 'Color', c_red, 'MarkerFaceColor', 'w', ...
    'MarkerSize', 5.2, 'LineWidth', 1.2, 'DisplayName', '独立未见位置实测均值（17点，各3对）');
setup_ax(ax, 10.5);
xlim(ax, [0 32]); ylim(ax, [0.05 1.08]);
xlabel(ax, '位置（mm）', 'FontName', 'SimSun', 'FontSize', 11.5);
ylabel(ax, '空载基准电流（A）', 'FontName', 'SimSun', 'FontSize', 11.5);
title(ax, '位置相关空载电流主表与独立未见位置验证', 'FontName', 'SimSun', 'FontSize', 12, 'FontWeight', 'bold');
lgd = legend(ax, 'Location', 'northwest', 'FontName', 'SimSun', 'FontSize', 9.5);
lgd.Box = 'on'; lgd.EdgeColor = [0.7 0.7 0.7];
text(ax, 18.5, 0.24, sprintf('独立未见位置 RMSE = 0.0098 A\n全行程跨度：0.12～1.00 A'), ...
    'FontName', 'SimSun', 'FontSize', 9.5, 'BackgroundColor', [0.97 0.98 1.0], ...
    'EdgeColor', c_blue, 'LineWidth', 0.7, 'Margin', 4);
save_fig(fig, 'fig15_pos_curve');

% =========================================================
% Fig 15b: 四类位置模型开发集 RMSE 对比
% =========================================================
fig = figure('Visible', 'off', 'Units', 'inches', 'Position', [1 1 5.0 2.15], 'Color', 'w');
ax = axes(fig); hold(ax, 'on');
vals = [9.62, 9.51, 4.61, 4.54] * 0.0012; % A
b = bar(ax, 1:4, vals, 0.56, 'FaceColor', 'flat', 'EdgeColor', 'none');
b.CData(1,:) = c_red; b.CData(2,:) = [0.89 0.50 0.25];
b.CData(3,:) = [0.35 0.65 0.85]; b.CData(4,:) = c_blue;
for k = 1:4
    text(ax, k, vals(k) + 0.00045, sprintf('%.4f', vals(k)), ...
        'HorizontalAlignment', 'center', 'FontName', 'Times New Roman', 'FontSize', 9.5, ...
        'FontWeight', 'bold', 'Color', [0.15 0.15 0.15]);
end
setup_ax(ax, 10);
set(ax, 'XTick', 1:4, 'XTickLabel', {'全程线性', '二次多项式', '三次插值', '分段线性主表'}, ...
    'FontName', 'SimSun', 'XGrid', 'off');
ylim(ax, [0 0.0145]);
ylabel(ax, '开发集 RMSE（A）', 'FontName', 'SimSun', 'FontSize', 10.5);
title(ax, '候选位置模型拟合精度对比', 'FontName', 'SimSun', 'FontSize', 11.5, 'FontWeight', 'bold');
save_fig(fig, 'fig15_pos_models');

% =========================================================
% Fig 16a: 等效惯性电流加减速匹配差分回归（80对）
% =========================================================
t_s2b = readtable(fullfile(data_dir, 's2_b_pairs.csv'));
fig = figure('Visible', 'off', 'Units', 'inches', 'Position', [1 1 6.4 3.3], 'Color', 'w');
ax = axes(fig); hold(ax, 'on');
idx_mid = t_s2b.in_mid == 1;
idx_out = ~idx_mid;
scatter(ax, t_s2b.da_ms2(idx_out), t_s2b.dI_A(idx_out), 28, c_gray, 'o', ...
    'MarkerFaceColor', [0.85 0.85 0.85], 'LineWidth', 0.9, 'DisplayName', '边界扩展档（30对）');
scatter(ax, t_s2b.da_ms2(idx_mid), t_s2b.dI_A(idx_mid), 34, c_blue, 'filled', ...
    'MarkerFaceAlpha', 0.82, 'DisplayName', '建模中段（0.4～0.6 m/s^2，50对）');
Ka_SI = 3.030614754e-5 * 0.0012 * 1e6; % 0.036367 A/(m/s^2)
x_line = linspace(0.55, 1.35, 100);
plot(ax, x_line, Ka_SI * x_line, '-', 'Color', c_red, 'LineWidth', 1.8, ...
    'DisplayName', sprintf('冻结零截距回归：K_a = %.4f A/(m·s^{-2})', Ka_SI));
setup_ax(ax, 10.5);
xlim(ax, [0.55 1.35]); ylim(ax, [0.015 0.056]);
xlabel(ax, '同位置同速实测加速度差 \Deltaa（m/s^2）', 'FontName', 'SimSun', 'FontSize', 11);
ylabel(ax, '位置修正后电流差 \DeltaI（A）', 'FontName', 'SimSun', 'FontSize', 11);
title(ax, '加减速匹配差分法辨识等效惯性系数（80对实测）', 'FontName', 'SimSun', 'FontSize', 12, 'FontWeight', 'bold');
lgd = legend(ax, 'Location', 'northwest', 'FontName', 'SimSun', 'FontSize', 9.2);
lgd.Box = 'on'; lgd.EdgeColor = [0.7 0.7 0.7];
text(ax, 0.95, 0.022, sprintf('中段留出 RMSE = 0.0031 A\n等效惯性质量约 0.15 kg'), ...
    'FontName', 'SimSun', 'FontSize', 9.5, 'BackgroundColor', [0.97 0.98 1.0], ...
    'EdgeColor', c_blue, 'LineWidth', 0.7, 'Margin', 4);
save_fig(fig, 'fig16_inertia_fit');

% =========================================================
% Fig 16b: 独立留出工况验收：无惯性基线 vs 冻结惯性模型
% =========================================================
t_s2d = readtable(fullfile(data_dir, 's2_d_pairs.csv'));
fig = figure('Visible', 'off', 'Units', 'inches', 'Position', [1 1 5.1 2.2], 'Color', 'w');
ax = axes(fig); hold(ax, 'on');
vals = [0.03125, 0.00463, 0.00720];
b = bar(ax, [1 2], vals(1:2), 0.48, 'FaceColor', 'flat', 'EdgeColor', 'none');
b.CData(1,:) = c_red; b.CData(2,:) = c_blue;
yline(ax, 0.0072, '--', 'Color', c_gray, 'LineWidth', 1.1);
text(ax, 2.52, 0.0092, '验收上限 0.0072 A', 'FontName', 'SimSun', 'FontSize', 8.5, 'Color', c_gray, 'HorizontalAlignment', 'right');
text(ax, 1, vals(1)+0.0014, '0.0313 A', 'HorizontalAlignment', 'center', 'FontName', 'Times New Roman', 'FontSize', 10, 'FontWeight', 'bold', 'Color', c_red);
text(ax, 2, vals(2)+0.0110, '0.0046 A（-85.2%）', 'HorizontalAlignment', 'center', 'FontName', 'SimSun', 'FontSize', 9.5, 'FontWeight', 'bold', 'Color', c_blue);
setup_ax(ax, 10);
set(ax, 'XTick', [1 2], 'XTickLabel', {'无惯性补偿基线', '冻结惯性模型'}, 'FontName', 'SimSun', 'XGrid', 'off');
xlim(ax, [0.4 2.6]); ylim(ax, [0 0.038]);
ylabel(ax, '独立验收 RMSE（A）', 'FontName', 'SimSun', 'FontSize', 10.5);
title(ax, '独立留出工况预测误差对比（5对）', 'FontName', 'SimSun', 'FontSize', 11.5, 'FontWeight', 'bold');
save_fig(fig, 'fig16_inertia_val');

% =========================================================
% Fig 17a: 稳态滑动摩擦双分支特性（17档速度 × 5轮 = 85往返）
% =========================================================
t_s3a = readtable(fullfile(data_dir, 's3_friction_pairs.csv'));
fig = figure('Visible', 'off', 'Units', 'inches', 'Position', [1 1 6.4 3.35], 'Color', 'w');
ax = axes(fig); hold(ax, 'on');
scatter(ax, t_s3a.speed_mm_s, t_s3a.pos_A, 18, c_blue, 'o', 'MarkerFaceColor', c_blue, 'MarkerFaceAlpha', 0.45, 'DisplayName', '正向实测（85趟）');
scatter(ax, t_s3a.speed_mm_s, t_s3a.neg_A, 18, c_red, 's', 'MarkerFaceColor', c_red, 'MarkerFaceAlpha', 0.45, 'DisplayName', '反向实测（85趟）');
v_grid = linspace(2, 40, 100);
% Frozen F0 & F1 (converted raw -> A)
f0_pos = 90.8950 * 0.0012 * ones(size(v_grid));
f0_neg = -103.3672 * 0.0012 * ones(size(v_grid));
f1_pos = (84.1851 + 0.41215 * v_grid) * 0.0012;
f1_neg = (-98.2826 - 0.31220 * v_grid) * 0.0012;
plot(ax, v_grid, f0_pos, '--', 'Color', c_gray, 'LineWidth', 1.2, 'DisplayName', '纯库仑模型（常值）');
plot(ax, v_grid, f0_neg, '--', 'Color', c_gray, 'LineWidth', 1.2, 'HandleVisibility', 'off');
plot(ax, v_grid, f1_pos, '-', 'Color', c_blue, 'LineWidth', 2.0, 'DisplayName', '库仑+黏性模型（冻结）');
plot(ax, v_grid, f1_neg, '-', 'Color', c_red, 'LineWidth', 2.0, 'HandleVisibility', 'off');
yline(ax, 0, ':', 'Color', [0.5 0.5 0.5], 'LineWidth', 0.8, 'HandleVisibility', 'off');
setup_ax(ax, 10.5);
xlim(ax, [0 42]); ylim(ax, [-0.165 0.165]);
xlabel(ax, '匀速滑动速度（mm/s）', 'FontName', 'SimSun', 'FontSize', 11);
ylabel(ax, '稳态摩擦电流（A）', 'FontName', 'SimSun', 'FontSize', 11);
title(ax, '17档速度稳态摩擦电流特性（170趟全验收）', 'FontName', 'SimSun', 'FontSize', 12, 'FontWeight', 'bold');
lgd = legend(ax, 'Location', 'east', 'FontName', 'SimSun', 'FontSize', 8.8);
lgd.Box = 'on'; lgd.EdgeColor = [0.7 0.7 0.7];
save_fig(fig, 'fig17_friction_curve');

% =========================================================
% Fig 17b: 独立会话上纯库仑 vs 库仑+黏性误差对比
% =========================================================
fig = figure('Visible', 'off', 'Units', 'inches', 'Position', [1 1 5.0 3.35], 'Color', 'w');
ax = axes(fig); hold(ax, 'on');
% Independent session (17 pairs): [Pos RMSE, Pos P95, Neg RMSE, Neg P95]
f0_m = [7.8929, 15.3410, 9.3160, 17.5066] * 0.0012;
f1_m = [6.1146, 11.8303, 8.2539, 15.0698] * 0.0012;
M = [f0_m; f1_m]';
b = bar(ax, M, 'grouped', 'EdgeColor', 'none');
b(1).FaceColor = c_red; b(2).FaceColor = c_blue;
for k = 1:4
    text(ax, k-0.16, M(k,1)+0.0006, sprintf('%.4f', M(k,1)), 'HorizontalAlignment', 'center', 'FontName', 'Times New Roman', 'FontSize', 8.5, 'Color', c_red);
    text(ax, k+0.16, M(k,2)+0.0006, sprintf('%.4f', M(k,2)), 'HorizontalAlignment', 'center', 'FontName', 'Times New Roman', 'FontSize', 8.5, 'FontWeight', 'bold', 'Color', c_blue);
end
setup_ax(ax, 10);
set(ax, 'XTick', 1:4, 'XTickLabel', {'正向 RMSE', '正向 P95', '反向 RMSE', '反向 P95'}, 'FontName', 'SimSun', 'XGrid', 'off');
ylim(ax, [0 0.0255]);
ylabel(ax, '独立会话预测误差（A）', 'FontName', 'SimSun', 'FontSize', 10.5);
title(ax, '独立会话摩擦模型误差对比（17往返）', 'FontName', 'SimSun', 'FontSize', 11.5, 'FontWeight', 'bold');
lgd = legend(ax, {'纯库仑模型', '库仑+黏性模型'}, 'Location', 'northwest', 'FontName', 'SimSun', 'FontSize', 9.2);
lgd.Box = 'on'; lgd.EdgeColor = [0.7 0.7 0.7];
save_fig(fig, 'fig17_friction_cmp');

% =========================================================
% Fig 18a: 早期残差网络在独立评价中的短板暴露（坏结果对照）
% =========================================================
fig = figure('Visible', 'off', 'Units', 'inches', 'Position', [1 1 5.9 3.25], 'Color', 'w');
ax = axes(fig); hold(ax, 'on');
% E02: Loading RMSE 11.95 / P95 21.89; Overall HOLD RMSE 23.63 / P95 60.05; Continuous reversal HOLD RMSE 41.32 / P95 62.33
rmse_v = [11.95, 23.63, 41.32] * 0.0012;
p95_v  = [21.89, 60.05, 62.33] * 0.0012;
M18 = [rmse_v; p95_v]';
b = bar(ax, M18, 'grouped', 'EdgeColor', 'none');
b(1).FaceColor = c_blue; b(2).FaceColor = c_red;
for k = 1:3
    text(ax, k-0.15, M18(k,1)+0.002, sprintf('%.4f', M18(k,1)), 'HorizontalAlignment', 'center', 'FontName', 'Times New Roman', 'FontSize', 9, 'FontWeight', 'bold', 'Color', c_blue);
    text(ax, k+0.15, M18(k,2)+0.002, sprintf('%.4f', M18(k,2)), 'HorizontalAlignment', 'center', 'FontName', 'Times New Roman', 'FontSize', 9, 'FontWeight', 'bold', 'Color', c_red);
end
setup_ax(ax, 10.5);
set(ax, 'XTick', 1:3, 'XTickLabel', {'运动加载段', '全工况保持段', '高速换向后保持'}, 'FontName', 'SimSun', 'XGrid', 'off');
ylim(ax, [0 0.088]);
ylabel(ax, '电流预测误差（A）', 'FontName', 'SimSun', 'FontSize', 11);
title(ax, '早期残差网络独立评价误差分布（暴露保持短板）', 'FontName', 'SimSun', 'FontSize', 11.5, 'FontWeight', 'bold');
lgd = legend(ax, {'RMSE', '绝对误差 P95'}, 'Location', 'northwest', 'FontName', 'SimSun', 'FontSize', 9.5);
lgd.Box = 'on'; lgd.EdgeColor = [0.7 0.7 0.7];
text(ax, 2.35, 0.079, '正向连续换向终端偏差达 +0.074 A', 'FontName', 'SimSun', 'FontSize', 9, 'Color', c_red, 'FontWeight', 'bold', 'HorizontalAlignment', 'center');
save_fig(fig, 'fig18_bad_eval');

% =========================================================
% Fig 18b: 同位置配对诊断（16.5 mm，连续换向减直接到位，正向4窗口）
% =========================================================
fig = figure('Visible', 'off', 'Units', 'inches', 'Position', [1 1 5.9 3.25], 'Color', 'w');
ax = axes(fig); hold(ax, 'on');
% Positive direction paired diffs (raw -> A): windows 0-0.2, 0.2-1, 1-2, 2-3 s
meas_diff = [-10.84, -7.88, 0.07, 8.30] * 0.0012;
nn_diff   = [-58.73, -54.34, -56.78, -54.00] * 0.0012;
err_diff  = [47.89, 46.46, 56.85, 62.30] * 0.0012;
M_pair = [meas_diff; nn_diff; err_diff]';
b = bar(ax, M_pair, 'grouped', 'EdgeColor', 'none');
b(1).FaceColor = c_gray; b(2).FaceColor = c_amber; b(3).FaceColor = c_red;
yline(ax, 0, '-', 'Color', [0.2 0.2 0.2], 'LineWidth', 0.9, 'HandleVisibility', 'off');
setup_ax(ax, 10.5);
set(ax, 'XTick', 1:4, 'XTickLabel', {'0–0.2 s', '0.2–1 s', '1–2 s', '2–3 s'}, 'FontName', 'Times New Roman', 'XGrid', 'off');
ylim(ax, [-0.102 0.118]);
xlabel(ax, '到位后保持时间窗', 'FontName', 'SimSun', 'FontSize', 11);
ylabel(ax, '连续换向减直接到位差值（A）', 'FontName', 'SimSun', 'FontSize', 10.5);
title(ax, '同位置配对诊断：模型对历史记忆过度放大', 'FontName', 'SimSun', 'FontSize', 11.5, 'FontWeight', 'bold');
lgd = legend(ax, {'实测电流真实历史差', '早期模型预测补偿差', '最终预测误差差值'}, ...
    'Location', 'north', 'NumColumns', 2, 'FontName', 'SimSun', 'FontSize', 8.6);
lgd.Box = 'on'; lgd.EdgeColor = [0.7 0.7 0.7];
text(ax, 2.5, -0.091, '实测历史差仅约 0.013 A，早期模型误补偿约 -0.068 A', ...
    'FontName', 'SimSun', 'FontSize', 9, 'Color', [0.55 0.30 0.0], 'FontWeight', 'bold', 'HorizontalAlignment', 'center');
save_fig(fig, 'fig18_pair_diag');

% =========================================================
% Fig 19a: 跨日未见工况四模型分阶段 RMSE 消融对比（高潮图）
% =========================================================
fig = figure('Visible', 'off', 'Units', 'inches', 'Position', [1 1 6.2 3.25], 'Color', 'w');
ax = axes(fig); hold(ax, 'on');
% S5/D1 strict common mask (raw -> A): Startup, Loading, Arrival, Core Hold
r0_v     = [42.84, 40.83, 68.67, 60.20] * 0.0012;
r1_old_v = [54.15, 19.09,  6.45,  8.41] * 0.0012;
v2_noa_v = [27.44, 12.90,  9.35, 11.23] * 0.0012;
v2_frz_v = [27.85, 11.40,  6.75,  7.91] * 0.0012;
M19 = [r0_v; r1_old_v; v2_noa_v; v2_frz_v]';
b = bar(ax, M19, 'grouped', 'EdgeColor', 'none');
b(1).FaceColor = c_gray;
b(2).FaceColor = c_red;
b(3).FaceColor = c_amber;
b(4).FaceColor = c_blue;
% Highlight frozen model numbers
for k = 1:4
    text(ax, k+0.27, M19(k,4)+0.0022, sprintf('%.4f', M19(k,4)), ...
        'HorizontalAlignment', 'center', 'FontName', 'Times New Roman', 'FontSize', 8.5, 'FontWeight', 'bold', 'Color', c_blue);
end
setup_ax(ax, 10.2);
set(ax, 'XTick', 1:4, 'XTickLabel', {'启动前50ms', '全加载阶段', '到位0–0.2s', '核心保持0.2–2s'}, 'FontName', 'SimSun', 'XGrid', 'off');
ylim(ax, [0 0.112]);
ylabel(ax, '跨日验证 RMSE（A）', 'FontName', 'SimSun', 'FontSize', 11);
title(ax, '改进空载基准核心消融对比（跨日40条独立工况）', 'FontName', 'SimSun', 'FontSize', 11.5, 'FontWeight', 'bold');
lgd = legend(ax, {'纯机理基线', '原残差模型', '融合估速（无锚定）', '融合估速+在线锚定（冻结）'}, ...
    'Location', 'north', 'NumColumns', 2, 'FontName', 'SimSun', 'FontSize', 8.5);
lgd.Box = 'on'; lgd.EdgeColor = [0.7 0.7 0.7];
save_fig(fig, 'fig19_ablation_bar');

% =========================================================
% Fig 19b: 跨日代表试次实测与各模型预测波形对比
% =========================================================
t_w = readtable(fullfile(data_dir, 's3_rep_waveform.csv'));
fig = figure('Visible', 'off', 'Units', 'inches', 'Position', [1 1 6.2 3.25], 'Color', 'w');
ax = axes(fig); hold(ax, 'on');
% Find arrival moment
idx_arr = find(t_w.arrival_age_s >= 0, 1, 'first');
t_arr = t_w.t_s(idx_arr);
patch(ax, [t_arr max(t_w.t_s) max(t_w.t_s) t_arr], [0.32 0.32 0.72 0.72], ...
    [0.92 0.96 1.0], 'EdgeColor', 'none', 'HandleVisibility', 'off');
plot(ax, t_w.t_s, t_w.meas_A, '-', 'Color', c_lgray, 'LineWidth', 1.0, 'DisplayName', '实测反馈电流');
plot(ax, t_w.t_s, t_w.r0_A, ':', 'Color', c_gray, 'LineWidth', 1.4, 'DisplayName', '纯机理预测');
plot(ax, t_w.t_s, t_w.r1_orig_A, '--', 'Color', c_red, 'LineWidth', 1.3, 'DisplayName', '原残差预测');
plot(ax, t_w.t_s, t_w.c0_A, '-', 'Color', c_blue, 'LineWidth', 1.8, 'DisplayName', '改进冻结模型');
xline(ax, t_arr, '--', 'Color', [0.4 0.5 0.65], 'LineWidth', 0.9, 'HandleVisibility', 'off');
text(ax, t_arr + 0.08, 0.36, '到位保持段', 'FontName', 'SimSun', 'FontSize', 9, 'Color', [0.2 0.35 0.55]);
setup_ax(ax, 10.2);
xlim(ax, [0 max(t_w.t_s)]); ylim(ax, [0.32 0.72]);
xlabel(ax, '试次时间（s）', 'FontName', 'SimSun', 'FontSize', 11);
ylabel(ax, '空载电流（A）', 'FontName', 'SimSun', 'FontSize', 11);
title(ax, '跨日代表试次全过程电流预测贴合效果', 'FontName', 'SimSun', 'FontSize', 11.5, 'FontWeight', 'bold');
lgd = legend(ax, 'Location', 'southeast', 'FontName', 'SimSun', 'FontSize', 8.6);
lgd.Box = 'on'; lgd.EdgeColor = [0.7 0.7 0.7];
save_fig(fig, 'fig19_waveform');

% =========================================================
% Fig 20a: 三套独立/留出验证集泛化精度汇总
% =========================================================
fig = figure('Visible', 'off', 'Units', 'inches', 'Position', [1 1 6.1 3.25], 'Color', 'w');
ax = axes(fig); hold(ax, 'on');
% Full-point / common metrics (raw -> A): [4-fold dev 230, cross-day unseen 40 (A), cross-day repeat 58 (A)]
load_rmse = [9.64, 11.57, 10.56] * 0.0012;
arr_rmse  = [6.25,  6.93,  6.80] * 0.0012;
hold_rmse = [9.94,  8.04,  9.34] * 0.0012;
M20 = [load_rmse; arr_rmse; hold_rmse]';
b = bar(ax, M20, 'grouped', 'EdgeColor', 'none');
b(1).FaceColor = c_blue; b(2).FaceColor = c_green; b(3).FaceColor = c_red;
for k = 1:3
    text(ax, k-0.22, M20(k,1)+0.0005, sprintf('%.4f', M20(k,1)), 'HorizontalAlignment', 'center', 'FontName', 'Times New Roman', 'FontSize', 8.5, 'Color', c_blue, 'FontWeight', 'bold');
    text(ax, k,      M20(k,2)+0.0005, sprintf('%.4f', M20(k,2)), 'HorizontalAlignment', 'center', 'FontName', 'Times New Roman', 'FontSize', 8.5, 'Color', [0.25 0.48 0.08], 'FontWeight', 'bold');
    text(ax, k+0.22, M20(k,3)+0.0005, sprintf('%.4f', M20(k,3)), 'HorizontalAlignment', 'center', 'FontName', 'Times New Roman', 'FontSize', 8.5, 'Color', c_red, 'FontWeight', 'bold');
end
setup_ax(ax, 10.2);
set(ax, 'XTick', 1:3, 'XTickLabel', {'四折跨会话（230条）', '跨日未见工况（40条）', '跨日复采（58条）'}, 'FontName', 'SimSun', 'XGrid', 'off');
ylim(ax, [0 0.0205]);
ylabel(ax, '电流预测 RMSE（A）', 'FontName', 'SimSun', 'FontSize', 11);
title(ax, '冻结模型在三套独立验证集上的泛化精度', 'FontName', 'SimSun', 'FontSize', 11.5, 'FontWeight', 'bold');
lgd = legend(ax, {'全加载阶段', '到位初期（0–0.2 s）', '核心保持（0.2–2 s）'}, 'Location', 'north', 'NumColumns', 3, 'FontName', 'SimSun', 'FontSize', 8.5);
lgd.Box = 'on'; lgd.EdgeColor = [0.7 0.7 0.7];
save_fig(fig, 'fig20_crossday');

% =========================================================
% Fig 20b: 21组预登记候选参数的双目标护栏选模图
% =========================================================
t_par = readtable(fullfile(data_dir, 's3_pareto.csv'));
fig = figure('Visible', 'off', 'Units', 'inches', 'Position', [1 1 5.9 3.25], 'Color', 'w');
ax = axes(fig); hold(ax, 'on');
idx_c0 = strcmp(t_par.candidate, 'C0_base_clamped');
idx_noa = strcmp(t_par.candidate, 'C0_anchor_off');
idx_3ms = strcmp(t_par.candidate, 'align_3_decoupled_dir_60');
idx_oth = ~(idx_c0 | idx_noa | idx_3ms);

% Guardrail line: C0 dev_load_p95 + 1.0 raw (= 0.0012 A)
guard_y = t_par.dev_load_p95_A(idx_c0) + 0.0012;
patch(ax, [0.0085 0.0140 0.0140 0.0085], [guard_y guard_y 0.0245 0.0245], ...
    [1.0 0.93 0.91], 'EdgeColor', 'none', 'HandleVisibility', 'off');
yline(ax, guard_y, '--', 'Color', c_red, 'LineWidth', 1.2, 'HandleVisibility', 'off');
text(ax, 0.0138, guard_y - 0.00022, '加载 P95 退化护栏线（+0.0012 A）', ...
    'HorizontalAlignment', 'right', 'FontName', 'SimSun', 'FontSize', 8.5, 'Color', c_red);

scatter(ax, t_par.s5_hold_rmse_A(idx_oth), t_par.dev_load_p95_A(idx_oth), 36, c_gray, 'o', ...
    'MarkerFaceColor', [0.78 0.78 0.78], 'LineWidth', 0.9, 'DisplayName', '其余预登记候选（18组）');
scatter(ax, t_par.s5_hold_rmse_A(idx_noa), t_par.dev_load_p95_A(idx_noa), 48, c_amber, 'd', ...
    'filled', 'MarkerEdgeColor', [0.4 0.3 0], 'DisplayName', '关闭在线锚定');
scatter(ax, t_par.s5_hold_rmse_A(idx_3ms), t_par.dev_load_p95_A(idx_3ms), 58, c_red, '^', ...
    'filled', 'DisplayName', '延时解耦候选（触碰护栏淘汰）');
scatter(ax, t_par.s5_hold_rmse_A(idx_c0), t_par.dev_load_p95_A(idx_c0), 85, c_blue, 'p', ...
    'filled', 'MarkerEdgeColor', [0 0.2 0.45], 'DisplayName', '冻结主模型（稳健胜出）');

setup_ax(ax, 10.2);
xlim(ax, [0.0085 0.0140]); ylim(ax, [0.0198 0.0246]);
xlabel(ax, '跨日未见工况核心保持 RMSE（A）', 'FontName', 'SimSun', 'FontSize', 10.5);
ylabel(ax, '跨日复采全加载 P95（A）', 'FontName', 'SimSun', 'FontSize', 10.5);
title(ax, '21组预登记候选双目标护栏选模对照', 'FontName', 'SimSun', 'FontSize', 11.5, 'FontWeight', 'bold');
lgd = legend(ax, 'Location', 'northeast', 'FontName', 'SimSun', 'FontSize', 8.1);
lgd.Box = 'on'; lgd.EdgeColor = [0.7 0.7 0.7];
save_fig(fig, 'fig20_pareto');

% =========================================================
% Fig 21: 第四阶段软弹簧低载接触首件实测波形（N 与 mm）
% =========================================================
t_p4 = readtable(fullfile(data_dir, 's4_soft_wave.csv'));
fig = figure('Visible', 'off', 'Units', 'inches', 'Position', [1 1 5.6 3.35], 'Color', 'w');
tlo = tiledlayout(fig, 2, 1, 'TileSpacing', 'compact', 'Padding', 'compact');

ax1 = nexttile(tlo); hold(ax1, 'on');
plot(ax1, t_p4.t_s, t_p4.pos_mm, '-', 'Color', c_blue, 'LineWidth', 1.6);
yline(ax1, 15.67, '--', 'Color', c_gray, 'LineWidth', 0.9);
text(ax1, 0.08, 15.74, '接触基准 15.67 mm', 'FontName', 'SimSun', 'FontSize', 8.6, 'Color', c_gray);
setup_ax(ax1, 9.8);
xlim(ax1, [0 max(t_p4.t_s)]); ylim(ax1, [15.52 16.05]);
ylabel(ax1, '位置（mm）', 'FontName', 'SimSun', 'FontSize', 10.5);
title(ax1, '软弹簧低载接触首件同步采集波形（50 \mus 链路）', 'FontName', 'SimSun', 'FontSize', 11.5, 'FontWeight', 'bold');
set(ax1, 'XTickLabel', []);

ax2 = nexttile(tlo); hold(ax2, 'on');
plot(ax2, t_p4.t_s, t_p4.force_est_N, '-', 'Color', c_red, 'LineWidth', 1.6);
yline(ax2, 0.0765, '--', 'Color', c_gray, 'LineWidth', 0.9);
text(ax2, 2.7, 0.088, '保持载荷 0.077 N（回退归零）', 'FontName', 'SimSun', 'FontSize', 9, 'Color', c_red, 'FontWeight', 'bold', 'HorizontalAlignment', 'center');
setup_ax(ax2, 9.8);
xlim(ax2, [0 max(t_p4.t_s)]); ylim(ax2, [-0.012 0.105]);
xlabel(ax2, '时间（s）', 'FontName', 'SimSun', 'FontSize', 10.5);
ylabel(ax2, '参考接触力（N）', 'FontName', 'SimSun', 'FontSize', 10.5);

save_fig(fig, 'fig21_soft_contact');

disp('ALL_PPT4_FIGURES_DONE');
end
