"""Opt-in, CPU-only comparison jobs. No model downloads or checkpoint loading."""
import json
import os
import subprocess
import sys
from time import perf_counter
from importlib import metadata
from threading import BoundedSemaphore

SEED = 311
TIMEOUT = 45
MAX_REPLAY = 90
SPECS = {"forest": ("Random Forest","scikit-learn",500),
         "xgb": ("XGBoost","xgboost",1000),
         "lstm": ("LSTM","torch",1500)}
SLOT = BoundedSemaphore(1)


def peak_memory():
    """Peak resident memory of this worker, not the server. Missing telemetry stays unknown."""
    try:
        if os.name=="nt":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [("cb",wintypes.DWORD),("faults",wintypes.DWORD),
                            ("peak",ctypes.c_size_t),("rest",ctypes.c_size_t*7)]

            info = Counters()
            info.cb = ctypes.sizeof(info)
            handle = ctypes.c_void_p(-1)  # Current process pseudo-handle.
            if ctypes.windll.psapi.GetProcessMemoryInfo(handle,ctypes.byref(info),info.cb):
                return round(info.peak/(1024**2),1)
            return None
        import resource
        divisor = 1024**2 if sys.platform=="darwin" else 1024
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/divisor,1)
    except (ImportError,OSError,AttributeError):
        return None


def compare(kind, panel, indices, runtime=None):
    _,package,minimum = SPECS[kind]
    if len(panel.samples)<minimum:
        return {},f"需 {minimum} 筆已到期訓練樣本，目前 {len(panel.samples)} 筆",None
    try:
        try:
            version = metadata.version(package)
        except metadata.PackageNotFoundError:
            if kind!="xgb":
                raise
            version = "cpu-"+metadata.version("xgboost-cpu")
    except metadata.PackageNotFoundError:
        return {},"缺少本機套件 "+package,None
    if not SLOT.acquire(False):
        return {},"選用模型工作執行中，請稍後重試",version
    started = perf_counter()
    try:
        jobs = []
        for i in indices[-(MAX_REPLAY+1):]:
            if i not in panel.features:
                continue
            rows,_ = panel.train(i,size=minimum)
            if len(rows)==minimum:
                jobs.append(i)
        if not jobs:
            return {},"缺少可用特徵或訓練樣本",version
        if len(panel.dates)>10000:
            return {},"超過單次 10,000 日資源上限",version
        payload = dict(kind=kind,indices=jobs,prices=panel.level,features=panel.features,
                       starts=[panel.index[d] for d in panel.starts],h=panel.h)
        env = dict(os.environ,CUDA_VISIBLE_DEVICES="",OMP_NUM_THREADS="1",MKL_NUM_THREADS="1",
                   OPENBLAS_NUM_THREADS="1",NUMEXPR_NUM_THREADS="1")
        res = subprocess.run([sys.executable,"-B","-X","utf8","-m",__name__],
                             input=json.dumps(payload),capture_output=True,encoding="utf8",
                             env=env,timeout=TIMEOUT)
        if res.returncode:
            return {},"選用套件無法載入或工作程序失敗",version
        response = json.loads(res.stdout)
        if runtime is not None:
            runtime["peakMiB"] = response["peakMiB"]
        return {row["i"]:row for row in response["rows"]},"",version
    except subprocess.TimeoutExpired:
        return {},f"超過 {TIMEOUT} 秒訓練時間上限",version
    except (OSError,ValueError):
        return {},"無法執行選用模型",version
    finally:
        if runtime is not None:
            runtime["elapsed"] = round(perf_counter()-started,3)
        SLOT.release()


def run(payload):
    from bisect import bisect_right
    kind,p,h = payload["kind"],payload["prices"],payload["h"]
    if kind=="forest":
        from sklearn.ensemble import RandomForestRegressor
    elif kind=="xgb":
        from xgboost import XGBRegressor
    elif kind=="lstm":
        import torch
        torch.set_num_threads(1)
        torch.use_deterministic_algorithms(True)
    size = SPECS[kind][2]

    def features(i):
        if kind=="lstm":
            return [[100*(p[j]/p[j-1]-1)] for j in range(i-9,i+1)]
        return payload["features"][str(i)]

    def train(i):
        stop = bisect_right(payload["starts"],i-h)
        ids = payload["starts"][stop-size:stop]
        if len(ids)!=size or ids[-1]+h>i:
            raise ValueError("無有效訓練區間")
        x = [features(j) for j in ids]
        y = [100*(p[j+h]/p[j]-1) for j in ids]
        if kind=="lstm":
            torch.manual_seed(SEED)
            net,head = torch.nn.LSTM(1,8,batch_first=True),torch.nn.Linear(8,1)
            opt = torch.optim.Adam([*net.parameters(),*head.parameters()],lr=.02)
            tx,ty = torch.tensor(x),torch.tensor(y)
            mean,std = ty.mean(),ty.std().clamp_min(1e-6)
            for _ in range(12):
                opt.zero_grad()
                pred = head(net(tx)[0][:,-1]).flatten()
                loss = torch.mean((pred-(ty-mean)/std)**2)
                loss.backward()
                opt.step()
            with torch.no_grad():
                last = net(torch.tensor([features(i)]))[0][:,-1]
                return float((head(last)*std+mean).item())
        model = (RandomForestRegressor(n_estimators=16,min_samples_leaf=10,max_depth=4,
                                      random_state=SEED,n_jobs=1) if kind=="forest" else
                 XGBRegressor(n_estimators=24,max_depth=3,learning_rate=.08,
                              objective="reg:squarederror",random_state=SEED,n_jobs=1))
        return float(model.fit(x,y).predict([features(i)])[0])

    results = []
    for i in payload["indices"]:
        try:
            from math import isfinite
            center = train(i)
            if not isfinite(center):
                raise ValueError("估計值無效")
            results.append(dict(i=i,center=center))
        except (ValueError,ArithmeticError,RuntimeError) as exc:
            results.append(dict(i=i,error="訓練失敗 "+type(exc).__name__))
    return results


if __name__=="__main__":
    print(json.dumps(dict(rows=run(json.load(sys.stdin)),peakMiB=peak_memory())))
