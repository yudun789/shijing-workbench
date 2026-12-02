"""Run owned checkpointed inference processes; pausing never leaks GPU children."""
import json,subprocess,time
from core import ROOT

def run_worker(script,task,log,progress,phase):
    with log.open('wb') as output:
        p=subprocess.Popen([str(ROOT/'工具/Qwen运行环境/Scripts/python.exe'),str(ROOT/'拾璟工作台'/script),str(task)],stdout=output,stderr=output,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            while p.poll() is None:
                time.sleep(.5)
                try:state=json.loads(task.read_text(encoding='utf-8'))
                except (OSError,json.JSONDecodeError):state={}
                label={'content':'提炼口播要点','transcribe':'本地转写','voice_instruction':'本地转写修改意见','design_skill_instruction':'本机模型理解修改意见','design_skill_plan':'Frontend Slides 本地版式规划','design_skill_review':'Impeccable 本地截图复核','design_skill_sample':'分析项目样片截图'}.get(phase,'本地处理逐段保存')
                from queue_context import worker_message
                progress('waiting_resource' if state.get('status')=='waiting_resource' else phase,worker_message(state,label))
            if p.returncode:raise ValueError('本地模型任务失败，已有结果保留；详情见任务日志')
            return json.loads(task.read_text(encoding='utf-8'))
        finally:
            if p.poll() is None:p.terminate();p.wait(timeout=30)
