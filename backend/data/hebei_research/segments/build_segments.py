# -*- coding: utf-8 -*-
"""从 raw_*.txt 转录表生成 segment_*.json。
所有原始行均来自本会话 web_fetch 成功的页面（见各 raw 文件头部注释）。
校验：1) 分数逐分递减；2) 位次区间连续且 累计=上行累计+同分人数；
3) 与其他已抓取来源的锚点/逐行交叉核对。任一校验失败则不输出该文件。
"""
import json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
RETRIEVED = "2026-12-08"

GK_P = "赶考生（gankaosheng.com，转载河北省教育考试院考生成绩统计表）"
URL_P26 = "http://www.gankaosheng.com/line/9y008953.html"
URL_H26 = "http://www.gankaosheng.com/line/900v8818.html"
URL_24 = "https://www.gankaosheng.com/line/z55m61628.html"

# ---- 交叉核对数据（全部来自本会话 web_fetch 成功的页面） ----
# 教育在线《2026年河北高考考生成绩统计表（物理类、历史类）》2026-06-25
# https://gaokao.eol.cn/he_bei/dongtai/202606/t20260625_2748920.shtml （抓取成功，可见 701及以上~677）
EOL_2026_P = {700:(2,36),699:(10,46),698:(6,52),697:(14,66),696:(9,75),695:(8,83),694:(9,92),
 693:(19,111),692:(19,130),691:(21,151),690:(26,177),689:(25,202),688:(26,228),687:(30,258),
 686:(28,286),685:(40,326),684:(38,364),683:(38,402),682:(42,444),681:(35,479),680:(48,527),
 679:(51,578),678:(67,645),677:(67,712)}
EOL_2026_P_AGG = (34,34)
# 高考100《2026河北高考一分一段表和位次对照表完整汇总》2026-06-24
# https://www.gk100.com/read_45465773.htm （抓取成功，正文锚点）
GK100_2026_P = {660:2538,640:7230,620:16111,600:29425,590:38006,560:70713,540:98045,490:173693,460:216133,440:241037}
GK100_2026_H = {640:686,630:1346,620:2415,590:8372,560:19205,550:23855,540:29099,490:60574,460:82130,440:97179}
# 高考100《2025年河北省分数位次对照表》 https://m.gk100.com/read_37202685.htm （抓取成功）
GK100_2025_P = {499:162246,459:224230,200:361477}
GK100_2025_H = {527:33954,477:64897,200:236503}
GK100_2024_P = {484:148325,448:207066}
GK100_2024_H = {506:34400,449:65868}
# 福建高考网转载官方《2024年河北省普通高校招生物理科目组合、历史科目组合考生成绩统计表》
# http://m.555edu.com/news/detail/id/398919.html （抓取成功，来源标注河北省教育考试院）
EDU555_2024_P = {688:(9,40),687:(6,46),686:(5,51),685:(5,56),684:(7,63),683:(7,70),682:(7,77),
 681:(15,92),680:(21,113),679:(15,128),678:(11,139),677:(16,155),676:(21,176),675:(17,193),
 674:(17,210),673:(18,228),672:(28,256),671:(35,291),670:(22,313),669:(28,341),668:(29,370),
 667:(26,396),666:(37,433),665:(44,477),664:(40,517),663:(46,563),662:(40,603),661:(57,660),
 660:(60,720),659:(64,784),620:(320,7388),600:(563,15950),576:(770,31850)}
EDU555_2024_P_AGG = (31,31)
EDU555_2024_H = {672:(1,33),671:(0,33),670:(7,40),669:(3,43),668:(5,48),667:(6,54),666:(6,60),
 665:(6,66),664:(8,74),663:(7,81),662:(8,89),661:(4,93),660:(14,107),659:(5,112),
 620:(105,1919),600:(125,4300),595:(181,5114)}
EDU555_2024_H_AGG = (32,32)

PDF_NOTE = ("官方原文为PDF附件（https://file.hebeea.edu.cn/upload/resources/file/2026/06/24/27144.pdf，"
            "链接自 https://www.hebeea.edu.cn/c/2026-06-24/493215.html，2026-06-24发布，索引页 web_fetch 成功），"
            "web_fetch 不支持 application/pdf 未能直接解析；行数据取自赶考生转载页（web_fetch 成功），"
            "并通过位次区间连续性校验（每行累计=上一行累计+同分人数）及下列交叉核对。")

DATASETS = {
 "segment_2026_physics": dict(raw="raw_2026_physics.txt", year=2026, subject="物理",
   source=dict(id="src-seg-p", publisher=GK_P,
     title="最新：2026河北高考一分一段表物理类位次查询（2025排名对比）", url=URL_P26,
     published="2026-07-31", retrieved=RETRIEVED,
     locator="页面表格『2026年』列：分数/位次区间/同分人数（701~750合并档及700–140逐分行）；cumulative取位次区间上限"),
   agg_label="701及以上（701~750）",
   pair_checks=EOL_2026_P, agg_check=EOL_2026_P_AGG,
   cum_checks=GK100_2026_P,
   extra_gaps=[
     "交叉核对：700–677分段与教育在线转载页（https://gaokao.eol.cn/he_bei/dongtai/202606/t20260625_2748920.shtml，2026-06-25发布，web_fetch成功）逐行一致（人数与累计人数均一致）。",
     "交叉核对：660/640/620/600/590/560/540/490/460/440分累计人数与高考100（https://www.gk100.com/read_45465773.htm，web_fetch成功）一致。",
     "微信公众号转载（mp.weixin.qq.com，biz=MjM5OTM5MTQzOA==）被验证码拦截，未能抓取。",
     PDF_NOTE]),
 "segment_2026_history": dict(raw="raw_2026_history.txt", year=2026, subject="历史",
   source=dict(id="src-seg-h", publisher=GK_P,
     title="最新排名查询：2026河北高考一分一段历史类位次表（对比2025）", url=URL_H26,
     published="2026-07-31", retrieved=RETRIEVED,
     locator="页面表格『2026年』列：分数/位次区间/同分人数（671~750合并档及670–140逐分行）；cumulative取位次区间上限"),
   agg_label="671及以上（671~750）",
   pair_checks=None, agg_check=None,
   cum_checks=GK100_2026_H,
   extra_gaps=[
     "交叉核对：640/630/620/590/560/550/540/490/460/440分累计人数与高考100（https://www.gk100.com/read_45465773.htm，web_fetch成功）一致。",
     "教育在线转载页抓取成功但可见部分历史列为空（其表格自671及以上档起），历史逐行未能与其直接比对，依赖区间连续性校验与高考100锚点核对。",
     PDF_NOTE]),
 "segment_2025_physics": dict(raw="raw_2025_physics.txt", year=2025, subject="物理",
   source=dict(id="src-seg-p25", publisher=GK_P,
     title="最新：2026河北高考一分一段表物理类位次查询（2025排名对比）", url=URL_P26,
     published="2026-07-31", retrieved=RETRIEVED,
     locator="页面表格『2025年』对比列：分数/位次区间/同分人数（693~750合并档及692–140逐分行）；cumulative取位次区间上限"),
   agg_label="693及以上（693~750）",
   pair_checks=None, agg_check=None,
   cum_checks=GK100_2025_P,
   extra_gaps=[
     "2025年数据取自赶考生2026年页面的『2025年』对比列（同一 web_fetch 成功页面）；未单独抓取2025年官方原表。",
     "交叉核对：499分→162246、459分→224230、200分→361477 与高考100《2025年河北省分数位次对照表》（https://m.gk100.com/read_37202685.htm，web_fetch成功）一致。"]),
 "segment_2025_history": dict(raw="raw_2025_history.txt", year=2025, subject="历史",
   source=dict(id="src-seg-h25", publisher=GK_P,
     title="最新排名查询：2026河北高考一分一段历史类位次表（对比2025）", url=URL_H26,
     published="2026-07-31", retrieved=RETRIEVED,
     locator="页面表格『2025年』对比列：分数/位次区间/同分人数（672~750合并档及671–140逐分行）；cumulative取位次区间上限"),
   agg_label="672及以上（672~750）",
   pair_checks=None, agg_check=None,
   cum_checks=GK100_2025_H,
   extra_gaps=[
     "2025年数据取自赶考生2026年页面的『2025年』对比列（同一 web_fetch 成功页面）；未单独抓取2025年官方原表。",
     "交叉核对：527分→33954、477分→64897、200分→236503 与高考100《2025年河北省分数位次对照表》（https://m.gk100.com/read_37202685.htm，web_fetch成功）一致。"]),
 "segment_2024_physics": dict(raw="raw_2024_physics.txt", year=2024, subject="物理",
   source=dict(id="src-seg-p24", publisher=GK_P,
     title="2024河北高考一分一段表（历史类+物理类）位次查询", url=URL_24,
     published="2025-06-20", retrieved=RETRIEVED,
     locator="页面表格『物理类』列：分数/位次区间/同分人数（689~750合并档及688–140逐分行）；cumulative取位次区间上限"),
   agg_label="689及以上（689~750）",
   pair_checks=EDU555_2024_P, agg_check=EDU555_2024_P_AGG,
   cum_checks=GK100_2024_P,
   extra_gaps=[
     "交叉核对：688–659及620/600/576分与福建高考网转载官方表（http://m.555edu.com/news/detail/id/398919.html，来源标注河北省教育考试院，web_fetch成功）逐行一致；689及以上合并档31/31一致。",
     "交叉核对：484分→148325、448分→207066 与高考100（https://m.gk100.com/read_37202685.htm，web_fetch成功）一致。"]),
 "segment_2024_history": dict(raw="raw_2024_history.txt", year=2024, subject="历史",
   source=dict(id="src-seg-h24", publisher=GK_P,
     title="2024河北高考一分一段表（历史类+物理类）位次查询", url=URL_24,
     published="2025-06-20", retrieved=RETRIEVED,
     locator="页面表格『历史类』列：分数/位次区间/同分人数（673~750合并档及672–140逐分行）；cumulative取位次区间上限"),
   agg_label="673及以上（673~750）",
   pair_checks=EDU555_2024_H, agg_check=EDU555_2024_H_AGG,
   cum_checks=GK100_2024_H,
   extra_gaps=[
     "671分档同分人数为0（来源如实公布为0，累计人数保持33不变），已按0记录，未猜测。",
     "交叉核对：672–659及620/600/595分与福建高考网转载官方表（http://m.555edu.com/news/detail/id/398919.html，web_fetch成功）逐行一致；673及以上合并档32/32一致。",
     "交叉核对：506分→34400、449分→65868 与高考100（https://m.gk100.com/read_37202685.htm，web_fetch成功）一致。"]),
}

def parse_raw(path):
    agg = None; rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"): continue
            s, lo, hi, cnt = line.split("|")
            lo, hi, cnt = int(lo), int(hi), int(cnt)
            if s.endswith("+"):
                assert agg is None, "多个合并档"
                agg = (int(s[:-1]), lo, hi, cnt)
            else:
                rows.append((int(s), lo, hi, cnt))
    return agg, rows

def validate(name, agg, rows, cfg):
    errs = []
    if agg:
        a_s, a_lo, a_hi, a_cnt = agg
        if not (a_lo == 1 and a_hi == a_cnt): errs.append(f"合并档区间异常 {agg}")
        prev_hi = a_hi; prev_score = a_s  # 合并档下限分数
    else:
        prev_hi = 0; prev_score = None
    for i, (s, lo, hi, cnt) in enumerate(rows):
        if prev_score is not None and s != prev_score - 1:
            errs.append(f"分数不连续: {prev_score} -> {s}")
        if cnt > 0:
            if lo != prev_hi + 1: errs.append(f"{s}: 区间下限 {lo} != 上行累计+1 ({prev_hi+1})")
            if hi != prev_hi + cnt: errs.append(f"{s}: 累计 {hi} != 上行累计+同分 ({prev_hi}+{cnt})")
            if cnt != hi - lo + 1: errs.append(f"{s}: 同分人数 {cnt} != 区间宽度 {hi-lo+1}")
        else:
            if not (lo == hi == prev_hi): errs.append(f"{s}: 0人档区间异常 {lo}~{hi} (应为{prev_hi})")
        prev_hi = hi; prev_score = s
    by_score = {s: (cnt, hi) for s, lo, hi, cnt in rows}
    if cfg.get("pair_checks"):
        for s, (cnt, cum) in cfg["pair_checks"].items():
            got = by_score.get(s)
            if got != (cnt, cum): errs.append(f"交叉核对失败 {s}: 本表{got} vs 对照{(cnt,cum)}")
    if cfg.get("agg_check") and agg:
        if (agg[3], agg[2]) != cfg["agg_check"]:
            errs.append(f"合并档交叉核对失败: {agg} vs {cfg['agg_check']}")
    if cfg.get("cum_checks"):
        for s, cum in cfg["cum_checks"].items():
            got = by_score.get(s)
            if got is None or got[1] != cum: errs.append(f"锚点核对失败 {s}: {got} vs 累计{cum}")
    return errs

def build(name, cfg):
    raw_path = os.path.join(HERE, cfg["raw"])
    if not os.path.exists(raw_path):
        print(f"[SKIP] {name}: 缺少 {cfg['raw']}"); return None
    agg, rows = parse_raw(raw_path)
    errs = validate(name, agg, rows, cfg)
    if errs:
        print(f"[FAIL] {name}:"); [print("   ", e) for e in errs]; return False
    out_rows = [dict(score=s, cumulative=hi, same_count=cnt) for s, lo, hi, cnt in rows]
    smin, smax = rows[-1][0], rows[0][0]
    n300700 = sum(1 for s, *_ in rows if 300 <= s <= 700)
    gaps = []
    if agg:
        gaps.append(f"{cfg['agg_label']}为官方合并公布档（累计{agg[2]}人），未逐分拆分，不列入rows；"
                    f"{agg[0]}–700分无逐分数据。")
    gaps.append(f"rows覆盖{smax}–{smin}分共{len(rows)}行（逐分连续）；其中300–700分区间{n300700}行。"
                f"任务要求300–700每1分：{'已全覆盖' if n300700 == 401 else '部分覆盖（见上条合并档说明）'}。")
    gaps.extend(cfg["extra_gaps"])
    obj = dict(year=cfg["year"], province="河北", first_subject=cfg["subject"],
               source=cfg["source"],
               coverage=dict(score_min=smin, score_max=smax, complete=False),
               rows=out_rows, gaps=gaps)
    out_path = os.path.join(HERE, name + ".json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    print(f"[OK] {name}.json rows={len(out_rows)} range={smax}-{smin} 300-700rows={n300700}")
    return True

if __name__ == "__main__":
    targets = sys.argv[1:] or list(DATASETS)
    results = {}
    for name in targets:
        results[name] = build(name, DATASETS[name])
    if any(v is False for v in results.values()):
        sys.exit(1)
