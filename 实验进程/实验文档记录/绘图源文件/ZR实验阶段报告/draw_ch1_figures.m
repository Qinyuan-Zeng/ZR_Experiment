function draw_ch1_figures()
% Draw Chapter 1 academic diagrams for 《力估计与自适应控制》
% Style: HIT Shenzhen thesis/proposal style — white background, #002060 deep blue
% header bars, dashed rounded grouping frames, crisp orthogonal arrows, SimSun + Times New Roman.
% Outputs: .fig, .svg, 400 dpi .png in ZR实验阶段报告/thesis_figs/

here = fileparts(mfilename('fullpath'));
root = fileparts(fileparts(fileparts(fileparts(here))));
out  = fullfile(root, '实验进程', '实验文档记录', 'ZR实验阶段报告', 'thesis_figs');
if ~isfolder(out), mkdir(out); end

navy  = [0.000 0.125 0.376]; % #002060 HIT proposal deep blue
blue  = [0.000 0.447 0.741]; % #0072BD
red   = [0.851 0.325 0.098]; % #D95319
dark  = [0.120 0.120 0.120];
gray  = [0.400 0.400 0.400];
lgray = [0.945 0.955 0.970];
lblue = [0.935 0.965 0.995];
lred  = [1.000 0.955 0.945];

% =========================================================
% 图 1-1 竖直单轴接触作业受力机理与动力学等效模型
% =========================================================
f = figure('Visible','off','Color','w','Position',[60 60 1000 440]);
ax = axes(f, 'Position', [0.01 0.02 0.98 0.96]);
hold(ax,'on'); axis(ax,'off'); xlim(ax,[0 100]); ylim(ax,[0 46]);

% Left dashed panel: physical schematic
rectangle(ax,'Position',[2 3 44 40],'Curvature',0.06,'EdgeColor',navy,'LineWidth',1.2,'LineStyle','--','FaceColor','w');
headerBox(ax, 10, 40.5, 28, 4.2, '竖直单轴（Z 轴）受力机理', navy);

% Fixed guide rail / base
rectangle(ax,'Position',[4.5 32 10 3.2],'EdgeColor',dark,'FaceColor',[0.86 0.88 0.90],'LineWidth',1.1);
text(ax, 9.5, 33.6, '定子 / 导轨', 'HorizontalAlignment','center','FontName','SimSun','FontSize',9.5);
plot(ax, [9.5 9.5], [11 32], '-', 'Color', gray, 'LineWidth', 2.0);

% Moving mass block m
rectangle(ax,'Position',[18 20.5 14 8.5],'Curvature',0.05,'EdgeColor',navy,'FaceColor',lblue,'LineWidth',1.5);
text(ax, 25, 25.8, '运动部件 m', 'HorizontalAlignment','center','FontName','SimSun','FontSize',10.5,'FontWeight','bold');
text(ax, 25, 22.8, '位移 x（向下为正）', 'HorizontalAlignment','center','FontName','SimSun','FontSize',8.8,'Color',gray);

% Contact tip + workpiece
plot(ax, [25 25], [14.5 20.5], '-', 'Color', dark, 'LineWidth', 2.2);
rectangle(ax,'Position',[21.5 13 7 1.6],'EdgeColor',dark,'FaceColor',[0.75 0.78 0.82],'LineWidth',1.0);
rectangle(ax,'Position',[16 6.5 18 6.5],'EdgeColor',dark,'FaceColor',[0.93 0.93 0.93],'LineWidth',1.2);
text(ax, 25, 9.8, '被压工件 / 弹性环境', 'HorizontalAlignment','center','FontName','SimSun','FontSize',9.5);

% Force arrows
% Downward driving force K_i * i
arrowV(ax, 22, 35.5, 29.2, blue, 2.0);
text(ax, 21, 36.8, '电磁驱动力 K_i i', 'HorizontalAlignment','center','FontName','SimSun','FontSize',9.5,'Color',blue,'FontWeight','bold');
% Downward gravity mg
arrowV(ax, 29, 34.5, 29.2, dark, 1.6);
text(ax, 34.5, 33.0, '重力 mg', 'HorizontalAlignment','left','FontName','SimSun','FontSize',9.5,'Color',dark);
% Upward/signed friction + position force
arrowV(ax, 14.8, 21.5, 28.5, gray, 1.5);
text(ax, 14.5, 19.2, '摩擦与位置力', 'HorizontalAlignment','center','FontName','SimSun','FontSize',8.8,'Color',gray,'BackgroundColor','w','Margin',1);
text(ax, 14.5, 16.5, 'F_f + F_p(x)', 'HorizontalAlignment','center','FontName','Times New Roman','FontSize',9.5,'Color',gray,'BackgroundColor','w','Margin',1);
% Upward contact reaction force F_c
arrowV(ax, 30.5, 13.0, 19.8, red, 2.2);
text(ax, 32.0, 16.4, '接触反力 F_c', 'HorizontalAlignment','left','FontName','SimSun','FontSize',10,'Color',red,'FontWeight','bold');
% Positive x direction indicator
arrowV(ax, 40.5, 28, 21, dark, 1.4);
text(ax, 42.2, 24.5, 'x (+)', 'HorizontalAlignment','left','FontName','Times New Roman','FontSize',10,'FontWeight','bold');

% Right dashed panel: force decomposition & sensorless estimation principle
rectangle(ax,'Position',[50 3 48 40],'Curvature',0.06,'EdgeColor',navy,'LineWidth',1.2,'LineStyle','--','FaceColor','w');
headerBox(ax, 58, 40.5, 32, 4.2, '电机电流分量分解与力估计原理', navy);

% Top box: total motor current
drawBox(ax, 53.5, 31.5, 41, 6.2, sprintf('电机实际反馈电流 I_{fb}(t) 所反映的总驱动负载\n电磁推力 = 自身空载动力学负载 + 外部接触力'), navy, lblue, 1.3, '-');

% Three decomposed components
arrowV(ax, 60.5, 31.5, 27.5, dark, 1.2);
arrowV(ax, 74.0, 31.5, 27.5, dark, 1.2);
arrowV(ax, 87.5, 31.5, 27.5, red,  1.4);

drawBox(ax, 53.0, 17.5, 14.5, 9.8, sprintf('位置与惯性项\nI_p(x) + \\alpha a\n重力/齿槽/加速'), dark, lgray, 1.1, '-');
drawBox(ax, 68.5, 17.5, 12.0, 9.8, sprintf('摩擦与残差\nI_f + \\DeltaI\n滑动与保持'), dark, lgray, 1.1, '-');
drawBox(ax, 81.5, 17.5, 13.5, 9.8, sprintf('外部接触力\nF_c(t)\n目标感知量'), red,  lred,  1.4, '-');

% Grouping bracket for I_0
plot(ax, [53.0 80.5], [15.5 15.5], '-', 'Color', blue, 'LineWidth', 1.4);
plot(ax, [53.0 53.0], [15.5 16.7], '-', 'Color', blue, 'LineWidth', 1.4);
plot(ax, [80.5 80.5], [15.5 16.7], '-', 'Color', blue, 'LineWidth', 1.4);
text(ax, 66.8, 13.6, '空载基准电流模型 I_{0,hat}(t)', 'HorizontalAlignment','center','FontName','SimSun','FontSize',9.5,'Color',blue,'FontWeight','bold');

% Bottom estimation box
arrowV(ax, 74.0, 12.2, 9.6, navy, 1.4);
drawBox(ax, 53.5, 4.5, 41, 5.0, '无传感器接触力估计： F_{hat}(t) = K_F [ I_{fb}(t) - I_{0,hat}(t) ] + b_F', navy, [0.94 0.99 0.95], 1.4, '-');

savePlot(f, out, '图1-1');

% =========================================================
% 图 1-2 ZRA 单轴实验平台硬件信号链与力估计/控制架构
% =========================================================
f = figure('Visible','off','Color','w','Position',[60 60 1020 380]);
ax = axes(f, 'Position', [0.01 0.02 0.98 0.96]);
hold(ax,'on'); axis(ax,'off'); xlim(ax,[0 100]); ylim(ax,[0 40]);

% Top reference sensor path (dashed, calibration only)
rectangle(ax,'Position',[53 28.5 34 8.5],'Curvature',0.08,'EdgeColor',red,'LineWidth',1.2,'LineStyle','--','FaceColor',lred);
text(ax, 70, 34.4, '外置参考测力通道（仅标定与独立验证）', 'HorizontalAlignment','center','FontName','SimSun','FontSize',9.8,'Color',red,'FontWeight','bold');
text(ax, 70, 30.8, '外部力传感器 -> 信号放大 -> 控制卡同步采集', 'HorizontalAlignment','center','FontName','SimSun','FontSize',9.2,'Color',dark);

% Main horizontal chain
drawBox(ax, 2.5,  14, 17, 10.5, sprintf('上位机\n轨迹规划与空载建模\n在线力估计与迭代学习'), navy, lblue, 1.4, '-');
drawBox(ax, 24.5, 14, 16, 10.5, sprintf('运动控制卡\n位置规划与伺服指令\n50 \\mus 同步采集'), dark, lgray, 1.3, '-');
drawBox(ax, 45.5, 14, 15, 10.5, sprintf('伺服驱动器\n电流环 / 位置伺服\n反馈电流 I_{fb}'), dark, lgray, 1.3, '-');
drawBox(ax, 65.5, 14, 15, 10.5, sprintf('ZRA 直线电机\nZ 轴竖直运动\nR 轴机械固定'), dark, lgray, 1.3, '-');
drawBox(ax, 85.0, 14, 13, 10.5, sprintf('接触环境\n弹性工件 / 试件\n接触反力 F_c'), dark, [0.96 0.96 0.96], 1.3, '-');

% Forward arrows
arrowH(ax, 19.5, 24.5, 19.2, dark, 1.3);
arrowH(ax, 40.5, 45.5, 19.2, dark, 1.3);
text(ax, 43.0, 21.0, '总线', 'HorizontalAlignment','center','FontName','SimSun','FontSize',8.5);
arrowH(ax, 60.5, 65.5, 19.2, dark, 1.3);
arrowH(ax, 80.5, 85.0, 19.2, dark, 1.3);

% Calibration feedback arrow (top)
plot(ax, [91.5 91.5], [24.5 32.8], '--', 'Color', red, 'LineWidth', 1.2);
arrowH(ax, 91.5, 87.0, 32.8, red, 1.2);
plot(ax, [53.0 32.5], [32.8 32.8], '--', 'Color', red, 'LineWidth', 1.2);
arrowV(ax, 32.5, 32.8, 24.5, red, 1.2);

% Bottom feedback loop: Encoder & Current -> Host
rectangle(ax,'Position',[24.5 2.0 56 8.0],'Curvature',0.08,'EdgeColor',blue,'LineWidth',1.2,'FaceColor',lblue);
text(ax, 52.5, 6.0, sprintf('同帧同步反馈信号链（50 \\mus 采样 / 5 ms 在线更新）\n编码器位置 x、规划位置 / 速度、反馈电流 I_{fb}'), ...
    'HorizontalAlignment','center','VerticalAlignment','middle','FontName','SimSun','FontSize',9.5,'Color',navy,'FontWeight','bold');

plot(ax, [73.0 73.0], [14.0 10.0], '-', 'Color', blue, 'LineWidth', 1.2);
plot(ax, [53.0 53.0], [14.0 10.0], '-', 'Color', blue, 'LineWidth', 1.2);
plot(ax, [24.5 11.0], [6.0  6.0],  '-', 'Color', blue, 'LineWidth', 1.3);
arrowV(ax, 11.0, 6.0, 14.0, blue, 1.3);

savePlot(f, out, '图1-2');

% =========================================================
% 图 1-3 全文研究内容与总体技术路线框图
% =========================================================
f = figure('Visible','off','Color','w','Position',[60 60 1020 420]);
ax = axes(f, 'Position', [0.01 0.02 0.98 0.96]);
hold(ax,'on'); axis(ax,'off'); xlim(ax,[0 100]); ylim(ax,[0 45]);

headerBox(ax, 28, 39.5, 44, 4.5, '环境变化下单轴无传感器力估计与自适应控制总体路线', navy);

% Three vertical columns (Chapters 2-3, Chapter 4, Chapter 5)
cols = [3, 36.5, 70];
wcol = 27;

% Column 1
rectangle(ax,'Position',[cols(1) 3 wcol 33],'Curvature',0.06,'EdgeColor',navy,'LineWidth',1.2,'LineStyle','--','FaceColor','w');
headerBox(ax, cols(1)+2, 32.5, wcol-4, 4.2, '阶段一：空载基准电流建模', navy);
drawBox(ax, cols(1)+2, 23.5, wcol-4, 6.8, sprintf('第 2 章  分项机理建模\n位置表 + 加减速惯性 +\n17 档稳态双分支摩擦'), dark, lgray, 1.1, '-');
arrowV(ax, cols(1)+wcol/2, 23.5, 20.5, dark, 1.1);
drawBox(ax, cols(1)+2, 13.0, wcol-4, 7.5, sprintf('第 3 章  连续动态基准\n融合估速 + 衰减记忆残差\n+ 匀速段在线偏置估计'), blue, lblue, 1.3, '-');
arrowV(ax, cols(1)+wcol/2, 13.0, 10.0, blue, 1.1);
drawBox(ax, cols(1)+2, 4.5,  wcol-4, 5.5, sprintf('独立盲测与 MLP 对比\n精度达 0.01 A / 0.05 N 级'), navy, [0.94 0.99 0.95], 1.2, '-');

% Column 2
rectangle(ax,'Position',[cols(2) 3 wcol 33],'Curvature',0.06,'EdgeColor',navy,'LineWidth',1.2,'LineStyle','--','FaceColor','w');
headerBox(ax, cols(2)+2, 32.5, wcol-4, 4.2, '阶段二：无传感器力估计', navy);
drawBox(ax, cols(2)+2, 23.5, wcol-4, 6.8, sprintf('第 4 章  带载同步标定\n0.2～3.0 N 多刚度试件\n标定系数 K_F 与零偏 b_F'), dark, lgray, 1.1, '-');
arrowV(ax, cols(2)+wcol/2, 23.5, 20.5, dark, 1.1);
drawBox(ax, cols(2)+2, 13.0, wcol-4, 7.5, sprintf('全程位置伺服在线估力\n实时扣除空载基准 I_{0,hat}\n引入接触前锁存护栏'), blue, lblue, 1.3, '-');
arrowV(ax, cols(2)+wcol/2, 13.0, 10.0, blue, 1.1);
drawBox(ax, cols(2)+2, 4.5,  wcol-4, 5.5, sprintf('带载消融独立验收\n输出可靠在线接触力信号'), navy, [0.94 0.99 0.95], 1.2, '-');

% Column 3
rectangle(ax,'Position',[cols(3) 3 wcol 33],'Curvature',0.06,'EdgeColor',navy,'LineWidth',1.2,'LineStyle','--','FaceColor','w');
headerBox(ax, cols(3)+2, 32.5, wcol-4, 4.2, '阶段三：自适应力跟踪控制', navy);
drawBox(ax, cols(3)+2, 23.5, wcol-4, 6.8, sprintf('第 5 章  接触力误差评价\n加载误差 / 峰值超调 /\n稳态保持偏差综合评估'), dark, lgray, 1.1, '-');
arrowV(ax, cols(3)+wcol/2, 23.5, 20.5, dark, 1.1);
drawBox(ax, cols(3)+2, 13.0, wcol-4, 7.5, sprintf('试次间迭代学习与自适应\n估计力误差驱动输入修正\n兼顾幅值与变化率约束'), blue, lblue, 1.3, '-');
arrowV(ax, cols(3)+wcol/2, 13.0, 10.0, blue, 1.1);
drawBox(ax, cols(3)+2, 4.5,  wcol-4, 5.5, sprintf('环境刚度变化复用验证\n少试次稳定准确力跟踪'), navy, [0.94 0.99 0.95], 1.2, '-');

% Arrows connecting the 3 stages
arrowH(ax, cols(1)+wcol, cols(2), 19.5, navy, 2.2);
arrowH(ax, cols(2)+wcol, cols(3), 19.5, navy, 2.2);

savePlot(f, out, '图1-3');

disp('CH1_FIGS_DONE');
end

function headerBox(ax, x, y, w, h, txt, navy)
rectangle(ax,'Position',[x y w h],'Curvature',0.15,'EdgeColor',navy,'FaceColor',navy,'LineWidth',1.0);
text(ax, x+w/2, y+h/2, txt, 'HorizontalAlignment','center','VerticalAlignment','middle', ...
    'FontName','SimSun','FontSize',10.5,'FontWeight','bold','Color','w');
end

function drawBox(ax, x, y, w, h, txt, ec, fc, lw, ls)
rectangle(ax,'Position',[x y w h],'Curvature',0.08,'EdgeColor',ec,'FaceColor',fc,'LineWidth',lw,'LineStyle',ls);
text(ax, x+w/2, y+h/2, txt, 'HorizontalAlignment','center','VerticalAlignment','middle', ...
    'FontName','SimSun','FontSize',9.6,'Color',[0.08 0.08 0.08]);
end

function arrowH(ax, x1, x2, y, col, lw)
plot(ax,[x1 x2],[y y],'-','Color',col,'LineWidth',lw);
s = sign(x2-x1);
patch(ax, x2 + [0 -1.3 -1.3]*s, y + [0 0.65 -0.65], col, 'EdgeColor','none');
end

function arrowV(ax, x, y1, y2, col, lw)
plot(ax,[x x],[y1 y2],'-','Color',col,'LineWidth',lw);
s = sign(y2-y1);
patch(ax, x + [0 0.55 -0.55], y2 + [0 -1.1 -1.1]*s, col, 'EdgeColor','none');
end

function savePlot(f, out, name)
stem = fullfile(out, name);
savefig(f, [stem '.fig']);
exportgraphics(f, [stem '.svg'], 'ContentType', 'vector');
exportgraphics(f, [stem '.png'], 'Resolution', 400);
close(f);
end
