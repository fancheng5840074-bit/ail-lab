"""Chinese retrieval, objective clarification and certificate demo. See README.md."""
import argparse,json,sys
from pathlib import Path
from ail import ROOT, IDS, execute, distinguish
import engine

LABELS={
 'count':'接纳最多项目','weight':'接纳项目的总权重最大','rooms':'全部安排，最少资源',
 'completion':'所有完工时刻之和最小','wcompletion':'带权完工时刻总和最小',
 'lateness':'最大有符号延迟最小'
}
def rank(text,backend):
    from retrieval import load_model, ranked, tfidf_scores, CAP
    import torch
    torch.set_num_threads(2)
    if not text.strip() or len(text)>CAP:
        raise ValueError('请输入 1 到 96 个字符的非空需求。')
    if backend=='transformer':
        scores=load_model().score([text])
    elif backend=='memory':
        from supplement import memory
        scores=memory([text])
    else:
        scores=tfidf_scores([text],backend)
    return ranked(scores)[0]

def confirm(fam):
    if fam=='interval':
        subset=input('每一项都要安排，且目标为尽量少用资源吗？[y 确认 / n 挑选部分 / 其他退出] ').strip()
        if subset=='y':
            return 'rooms'
        if subset!='n':
            return None
        methods=['count','weight']
        print('下表的一行为 [开始, 结束, 价值]，切换时间为 0。')
    else:
        methods=engine.SEQUENCE
        print('下表的一行为 [时长, 权重, 交期]，单机从 0 时刻开始工作。')
    w=distinguish(methods)
    if not w:
        return None
    print('以下是用于确认目标的示例，作业编号从 0 开始。')
    print('作业表',w['jobs'])
    for n,plan in enumerate(w['plans']):
        print(f'方案 {n+1}  {plan}')
    print('各方案在不同目标下的数值，列顺序同上')
    for m,s in zip(methods,w['scores_by_objective']):
        print(LABELS[m],s)
    reply=input('哪一列体现了你的目标？[方案编号 / 回车退出] ').strip()
    if reply not in [str(i+1) for i in range(len(methods))]:
        return None
    selected=methods[int(reply)-1]
    return selected if input('确认目标为“'+LABELS[selected]+'”吗？[y / 其他退出] ').strip()=='y' else None

def main():
    p=argparse.ArgumentParser()
    p.add_argument('request',nargs='?',type=Path,default=ROOT/'examples/home.json')
    p.add_argument('--backend',choices=['transformer','memory','ridge','centroid','cards'],default='transformer')
    p.add_argument('--query',help='只检索，不授权执行')
    p.add_argument('--ask',action='store_true',help='根据小例子人工确认缺失的目标')
    p.add_argument('--direct',action='store_true',help='只依据已确认的结构化任务，跳过文本模型')
    p.add_argument('--topk',type=int,choices=range(1,7),default=3)
    p.add_argument('--check',type=Path,help='复查独立提案，无须模型')
    a=p.parse_args()
    if a.query is not None:
        for i,m in enumerate(rank(a.query,a.backend)[:a.topk],1):
            print(i,m,LABELS[m])
        return
    req=json.loads(a.request.read_text(encoding='utf-8-sig'))
    task=req['task']
    if a.check:
        verified=engine.verify(task,json.loads(a.check.read_text(encoding='utf-8-sig')))
        print('通过' if verified else '拒绝')
        return 0 if verified else 1
    print('需求',req['text'])
    if type(task) is not dict or task.get('family') not in ('sequence','interval') or task.get('mode')!='standard':
        print('unsupported  不支持该模型，停止执行。')
        return 2
    if a.direct:
        order=IDS
    else:
        order=rank(req['text'],a.backend)
        print(f'文本候选（{a.backend}）',', '.join(order[:a.topk]))
    if 'objective' not in task and a.ask:
        chosen=confirm(task['family'])
        if not chosen:
            print('未确认，停止执行。')
            return 2
        task=dict(task,objective=chosen)
    if not engine.valid(task):
        print('unsupported  缺少已确认的目标，或模型不受支持。')
        return 2
    print('外部确认目标',task['objective'],LABELS[task['objective']])
    print('输入为',task['jobs'],'  切换间隔',task['gap'])
    answer=execute(task,order,6 if a.direct else a.topk)
    if answer['status']!='accepted':
        print(answer['status'],'  拒绝输出，系统没有擅自改写目标。')
        return 2
    prop=answer['proposal']
    print('核验通过，计划（编号从 0 开始）',prop['plan'],'  规范目标值',prop['claim'])
    if len(task['jobs'])<=7:
        check=engine.oracle(task)
        if prop['claim']!=check:
            raise RuntimeError('穷举不一致')
        print('独立穷举复核',check)
    print(json.dumps(prop,ensure_ascii=False,indent=2))

if __name__=='__main__':
    sys.exit(main())
