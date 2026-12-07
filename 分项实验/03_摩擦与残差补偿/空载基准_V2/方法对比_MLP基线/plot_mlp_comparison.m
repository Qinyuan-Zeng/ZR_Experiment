function plot_mlp_comparison(metricsFile, figureDirectory)
% Draw the fixed three-method comparison using the offline evaluation CSV.
here = fileparts(mfilename('fullpath'));
if nargin < 1
    metricsFile = fullfile(here, 'results', 'evaluation', 'mlp_comparison_metrics.csv');
end
if nargin < 2
    figureDirectory = fullfile(here, 'results', 'figures');
end
csv = readtable(metricsFile, 'TextType', 'string');
csv = csv(csv.mode == "A", :);
scopes = ["D2", "E_forward", "S5"];
scopeNames = ["D2", "E 正向", "S5 开发对照"];
windows = ["Startup", "Loading", "Arrival", "Hold"];
methods = ["R0_encoder", "R0_encoder_plus_MLP", "V2_frozen"];
modelNames = ["纯机理", "机理 + MLP", "V2 冻结模型"];
colors = [0.46 0.51 0.55; 0.74 0.38 0.13; 0.13 0.37 0.57];

if ~isfolder(figureDirectory)
    mkdir(figureDirectory);
end
fig = figure('Color', 'white', 'Position', [60 60 1350 570], 'Visible', 'off');
cleanup = onCleanup(@() close(fig));
layout = tiledlayout(fig, 1, 2, 'TileSpacing', 'compact', 'Padding', 'compact');
units = ["rmse_A", "p95_A"];
labels = ["RMSE", "绝对误差 P95"];
for panel = 1:2
    values = zeros(numel(scopes)*numel(windows), numel(methods));
    tickLabels = strings(size(values,1),1);
    i = 0;
    for gs = 1:numel(scopes)
        for ws = 1:numel(windows)
            i = i+1;
            tickLabels(i) = scopeNames(gs) + "  " + windows(ws);
            for m = 1:numel(methods)
                mask = csv.scope == scopes(gs) & csv.window == windows(ws) & csv.method == methods(m);
                assert(nnz(mask) == 1, 'Missing or duplicate comparison cell.');
                values(i,m) = csv.(units(panel))(mask);
            end
        end
    end
    ax = nexttile(layout);
    yyaxis(ax, 'left');
    bars = bar(ax, values, 'grouped');
    for m = 1:numel(methods)
        bars(m).FaceColor = colors(m,:);
        bars(m).EdgeColor = [0.16 0.19 0.21];
        bars(m).LineWidth = 0.4;
    end
    ax.FontName = 'SimSun';
    ax.FontSize = 9;
    ax.TickDir = 'in';
    ax.LineWidth = 0.8;
    ax.Box = 'on';
    ax.GridColor = [0.85 0.86 0.88];
    ax.GridAlpha = 0.65;
    ax.YGrid = 'on';
    ax.XGrid = 'off';
    ax.XTick = 1:numel(tickLabels);
    ax.XTickLabel = tickLabels;
    ax.XTickLabelRotation = 48;
    limit = [0, max(values, [], 'all')*1.08];
    assert(limit(2)>0 && all(isfinite(values), 'all'), 'Invalid metrics.');
    ax.YLim = limit;
    aTicks = ax.YTick;
    ylabel(ax, '电流误差 (A)');
    title(ax, labels(panel));
    yyaxis(ax, 'right');
    ax.YLim = 4.87*limit;
    ax.YTick = 4.87*aTicks;
    ax.YTickLabel = compose('%.3f', ax.YTick);
    ylabel(ax, '等效力误差 (N)');
    ax.YAxis(1).Color = [0.15 0.16 0.18];
    ax.YAxis(2).Color = [0.15 0.16 0.18];
    if panel == 1
        lg = legend(ax, bars, modelNames, 'Orientation', 'horizontal', 'Box', 'off', 'FontName', 'SimSun');
        lg.Layout.Tile = 'north';
    end
end
xlabel(layout, '误差定义为实测减预测。等效力按 4.87 N/A 换算。', 'FontName', 'SimSun');
exportgraphics(fig, fullfile(figureDirectory,'V2_MLP_method_comparison.svg'), 'ContentType','vector');
exportgraphics(fig, fullfile(figureDirectory,'V2_MLP_method_comparison.png'), 'Resolution',300);
end

