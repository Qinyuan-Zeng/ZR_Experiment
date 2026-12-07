function draw_fig21_method_comparison()
% 图 21 的数据源为冻结模型和 MLP 的离线方法对照。
here = fileparts(mfilename('fullpath'));
root = fullfile(here,'..','..','..','..');
source = fullfile(root,'分项实验','03_摩擦与残差补偿','空载基准_V2', ...
    '方法对比_MLP基线','results','anchor_ablation','anchor_metrics.csv');
data = readtable(source,'TextType','string');
data = data(data.mode=="A",:);
out = fullfile(here,'图21_方法对比');
if ~isfolder(out), mkdir(out); end
f = figure('Visible','off','Color','w','Position',[10 10 1200 455]);
done = onCleanup(@()close(f));
layout = tiledlayout(f,1,2,'TileSpacing','compact','Padding','compact');
scopes = ["D2","E_forward"];
phases = ["Startup","Loading","Arrival","Hold"];
methods = ["MLP_on","V2_on"];
ticks = ["D2 起步","D2 加载","D2 到位","D2 保持","E 起步","E 加载","E 到位","E 保持"];
keys = ["rmse_A","p95_A"];
panelTitle = ["(a) RMSE","(b) 绝对误差 P95"];
for panel=1:2
    values = zeros(8,2);
    for i=1:8
        for j=1:2
            k = data.scope==scopes(ceil(i/4)) & data.window==phases(mod(i-1,4)+1) ...
                & data.method==methods(j);
            assert(nnz(k)==1);
            values(i,j)=data.(keys(panel))(k);
        end
    end
    a=nexttile(layout);
    yyaxis(a,'left');
    b=bar(a,values,'grouped');
    b(1).FaceColor=[0.77 0.38 0.15];
    b(2).FaceColor=[0.12 0.36 0.58];
    a.FontName='SimSun'; a.FontSize=12;
    a.Box='on'; a.TickDir='in'; a.YGrid='on'; a.GridAlpha=.16;
    a.XTick=1:8; a.XTickLabel=ticks; a.XTickLabelRotation=36;
    a.YLim=[0,max(values,[],'all')*1.15];
    y=a.YLim; t=a.YTick;
    ylabel(a,'电流误差 (A)');
    title(a,panelTitle(panel),'FontName','SimSun','FontWeight','normal');
    yyaxis(a,'right');
    a.YLim=y*4.87; a.YTick=t*4.87; a.YTickLabel=compose('%.2f',a.YTick);
    ylabel(a,'等效推力误差 (N)');
    a.YAxis(1).Color=[.13 .13 .13]; a.YAxis(2).Color=[.13 .13 .13];
    if panel==1
        l=legend(a,b,{'机理＋MLP（含在线偏置估计）','冻结完整模型'}, ...
            'Box','off','Orientation','horizontal','FontName','SimSun','FontSize',12);
        l.Layout.Tile='north';
    end
end
exportgraphics(f,fullfile(out,'图21_空载模型分阶段误差.svg'),'ContentType','vector');
exportgraphics(f,fullfile(out,'图21_空载模型分阶段误差.png'),'Resolution',300);
end
