"""Environment-scoped manual source lifecycle. Only configuration and counters persist."""
import time
import uuid

from ..quant import catalog
from ..infra import policy
from ..adapters import provider
from . import import_schema, source_http, source_profiles as profiles, standard_import, transfer, transfer_catalog


class SourceManager:
    def __init__(self,root):
        self.root=root
        self.path=catalog.path(root).parent/"source_profiles.json"
        self.sample=None

    def load(self):
        if self.path.resolve()!=self.path:
            raise ValueError("來源設定檔路徑無效")
        if not self.path.exists():
            return dict(sources={},limits={})
        doc=transfer.load(self.path)
        if not isinstance(doc,dict) or not isinstance(doc.get("sources"),dict) or not isinstance(doc.get("limits"),dict):
            raise ValueError("來源設定格式損壞")
        return doc

    def save(self,state):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        transfer.write_atomic(self.path,state)

    def view(self,state):
        rows=[]
        primary=set()
        for item in sorted(state["sources"].values(),key=lambda r:(r["config"]["priority"],r["id"])):
            cfg=item["config"]
            group=(cfg["market"],cfg["kind"])
            first=item["enabled"] and group not in primary
            if first:
                primary.add(group)
            local=cfg["type"]=="local"
            host=None if local else source_http.endpoint(cfg["url"]).hostname
            rows.append(dict(item,provider=provider.description(cfg, item["id"]),primary=first,trust="使用者提供" if local else "第三方",
                             nextAllowed=state["limits"].get(host,0)))
        return dict(sources=rows,types=profiles.TYPES,kinds=import_schema.KINDS,zones=profiles.ZONES)

    def exchange(self,data):
        state=self.load()
        op=data.get("op")
        sources=state["sources"]
        if self.sample and self.sample["expires"]<time.monotonic():
            self.sample=None
        if op=="list":
            return self.view(state)
        ident=data.get("id") or ""
        if not isinstance(ident,str):
            raise ValueError("來源編號無效")
        if op=="save" and not ident:
            if len(sources)>=100:
                raise ValueError("每個環境最多 100 個來源")
            ident=uuid.uuid4().hex
            item=dict(id=ident,enabled=False,headers=[],mapping={},status="待測試",
                      attempts=0,successes=0,lastSuccess=None,config={})
        else:
            item=sources.get(ident)
            if not item or item["revision"]!=data.get("revision"):
                raise ValueError("來源設定已變更，請重新整理")
        if op=="save":
            cfg=profiles.settings(data.get("config"))
            if any(r["id"]!=ident and r["config"]["name"]==cfg["name"] for r in sources.values()):
                raise ValueError("來源名稱已存在")
            old=item["config"]
            if any(old.get(k)!=cfg[k] for k in cfg if k not in ("priority","frequency","purpose","interval")):
                item.pop("receipt", None)
                item.update(enabled=False,status="待測試",headers=[],mapping={},lastSuccess=None,
                            attempts=0,successes=0,fetches=0,received=0,lastReceived=None,
                            lastAttempt=None,observed=None,formatChange=None)
            item.update(config=cfg,revision=uuid.uuid4().hex)
            sources[ident]=item
        elif op=="disable":
            item.update(enabled=False,status="已停用",revision=uuid.uuid4().hex)
        elif op=="prefer":
            if not item["enabled"]:
                raise ValueError("請先測試並啟用備援來源")
            cfg=item["config"]
            group=[r for r in sources.values() if r["id"]!=ident and all(
                r["config"][k]==cfg[k] for k in ("market","kind"))]
            for pos,r in enumerate([item]+sorted(group,key=lambda r:r["config"]["priority"]),1):
                r["config"]["priority"]=pos
                r["revision"]=uuid.uuid4().hex
        elif op=="test":
            return self.test(state,item,data)
        elif op in ("map","enable","confirm"):
            return self.review(state,item,data)
        else:
            raise ValueError("來源操作無效")
        self.sample=None
        self.save(state)
        return dict(self.view(state),id=ident)

    def test(self,state,item,data):
        cfg=item["config"]
        online=cfg["type"]!="local"
        if online:
            if cfg["type"]=="page":
                raise ValueError(profiles.PAGE_NOTE)
            if not cfg["terms"] or data.get("termsChecked") is not True or data.get("online") is not True:
                raise ValueError("請先自行閱讀來源條款、確認使用權限，並明確允許本次連線")
            host=source_http.endpoint(profiles.build_url(cfg,data)).hostname
            policy.Approval(data["online"], paid=data["termsChecked"]).require(
                "custom", profiles.build_url(cfg,data), custom_host=source_http.endpoint(cfg["url"]).hostname,
                paid=cfg["auth"] != "none")
            if state["limits"].get(host,0)>time.time():
                raise ValueError("同網域尚在等待間隔，請稍後再手動測試")
            state["limits"][host]=time.time()+cfg["interval"]
            self.save(state)
        self.sample=None
        item["attempts"]+=1
        # Older counters measured validation, not file retrieval. Never backfill them.
        item["fetches"]=item.get("fetches",0)+1
        item["lastAttempt"]=catalog.now()
        try:
            if online:
                name,text=profiles.download(cfg,data)
            else:
                name,text=data.get("name"),data.get("content")
            if isinstance(text,str) and text.strip():
                item["received"]=item.get("received",0)+1
                item["lastReceived"]=catalog.now()
            defaults=dict(market=cfg["market"],source=cfg["name"])
            if cfg["symbol"]:
                defaults["symbol"]=cfg["symbol"]
            if online:
                defaults["url"]=cfg["url"]
            else:
                defaults["file_id"]=name
            args=dict(kind=cfg["kind"],name=name,content=text,defaults=defaults)
            cols=standard_import.exchange(self.root,dict(args,op="columns"))
            headers=cols["headers"]
            if any(source_http.credential_field(h) for h in headers):
                raise ValueError("來源包含疑似憑證欄位，請移除後再試")
            transfer_catalog.check_text(catalog.encode(headers))
            mapping={h:item["mapping"].get(h,v) for h,v in cols["mapping"].items()}
            seen=set()
            for h,v in mapping.items():
                if v in seen:
                    mapping[h]=""
                seen.add(v)
            drift=bool(item["headers"] and set(headers)!=set(item["headers"]))
            item["observed"]=headers
            if drift:
                item["formatChange"]=dict(at=item["lastAttempt"],
                     added=sorted(set(headers)-set(item["headers"])),
                     removed=sorted(set(item["headers"])-set(headers)))
            self.sample=dict(id=item["id"],revision=item["revision"],expires=time.monotonic()+600,
                             args=args,headers=headers,examples=cols["examples"],drift=drift)
            return self.preview(state,item,mapping)
        except source_http.RateLimited as exc:
            if online:
                state["limits"][host]=max(state["limits"][host],time.time()+exc.delay)
            item.update(status="來源限流")
            self.save(state)
            raise
        except (ValueError,TypeError,KeyError,ArithmeticError,RecursionError,AttributeError) as exc:
            self.sample=None
            item.update(status="測試失敗，請重新核對",enabled=False)
            self.save(state)
            if isinstance(exc,ValueError) and not (online and data.get("apiKey")):
                raise
            raise ValueError("來源測試失敗，請核對設定、格式、連線與授權") from None

    def check(self,item,mapping):
        cfg=item["config"]
        args=dict(self.sample["args"],op="preview",mapping=mapping)
        return standard_import.trial(self.root,args,cfg["kind"],profile=dict(cfg,id=item["id"]))

    def preview(self,state,item,mapping):
        sample=self.sample
        # A mapping can be corrected without downloading the file again.
        trial=self.check(item,mapping)
        counts=trial["counts"]
        blocked=bool(counts["rejected"] or counts["conflict"] or sample["drift"])
        if blocked:
            item.update(enabled=False,status="欄位變動，已隔離" if sample["drift"] else "資料異常，已隔離")
        else:
            if not sample.get("passed"):
                item["successes"]+=1
            sample["passed"]=True
            item["receipt"] = provider.receipt(sample["args"]["content"], item.get("receipt"))
            item.update(lastSuccess=catalog.now(),status="已啟用" if item["enabled"] else "預覽通過，待啟用")
        sample.update(mapping=mapping,approval=trial["approval"],blocked=blocked,token=uuid.uuid4().hex)
        self.save(state)
        report={k:trial[k] for k in ("preview","counts","total","changes")}
        return dict(self.view(state),id=item["id"],sample=dict(
            report,token=sample["token"],mapping=mapping,headers=sample["headers"],examples=sample["examples"],
            drift=sample["drift"],previous=item["headers"],blocked=blocked,issues=trial["issues"][:40],
            fields=import_schema.fields(item["config"]["kind"])))

    def review(self,state,item,data):
        sample=self.sample
        if (not sample or sample["expires"]<time.monotonic() or sample["id"]!=item["id"]
                or sample["revision"]!=item["revision"] or sample["token"]!=data.get("token")):
            raise ValueError("預覽已失效，請重新手動測試")
        if data["op"]=="map":
            mapping=data.get("mapping")
            if not isinstance(mapping,dict) or set(mapping)!=set(sample["headers"]):
                raise ValueError("請逐欄核對來源欄位")
            if sample["drift"] and data.get("acceptChange") is not True:
                raise ValueError("請先核對並明確確認欄位異動")
            drift=sample["drift"]
            sample["drift"]=False
            try:
                return self.preview(state,item,mapping)
            except Exception:
                sample["drift"]=drift
                raise
        if sample["blocked"] or data.get("confirm") is not True:
            raise ValueError("請先排除衝突，完成預覽並明確確認")
        cfg=item["config"]
        check=self.check(item,sample["mapping"])
        if check["approval"]!=sample["approval"]:
            item.update(enabled=False,status="比對資料變更，已隔離")
            self.sample=None
            self.save(state)
            raise ValueError("本機資料已變更，請重新手動測試")
        if data["op"]=="enable":
            item.update(enabled=True,headers=sample["headers"],mapping=sample["mapping"],status="已啟用",
                        revision=uuid.uuid4().hex)
            sample.update(revision=item["revision"],token=uuid.uuid4().hex)
            self.save(state)
            return dict(self.view(state),id=item["id"],token=sample["token"])
        if not item["enabled"] or item["mapping"]!=sample["mapping"]:
            raise ValueError("請先確認並啟用目前對應")
        args=dict(sample["args"],op="confirm",mapping=sample["mapping"],confirm=True,approval=sample["approval"])
        saved=standard_import.trial(self.root,args,cfg["kind"],profile=dict(cfg,id=item["id"]))
        self.sample=None
        return dict(self.view(state),id=item["id"],saved=saved)
