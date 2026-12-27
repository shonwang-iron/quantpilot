"""Data-source settings, parameter construction and format adapters. No implicit I/O."""
from datetime import date, datetime, time
import json
import re
from urllib.parse import parse_qsl, unquote, urlencode
from xml.etree.ElementTree import ParseError
from zoneinfo import ZoneInfo

from .. import news_data
from ..quant import catalog
from . import import_schema, import_tables, source_http, transfer_catalog

TYPES = dict(local="本機檔案", api="公開 API（JSON）", csv="CSV 網址", json="JSON 網址",
             feed="RSS／Atom", page="一般網頁")
ZONES = ("Asia/Taipei","America/New_York","UTC")
PARAMS = ("symbolParam","startParam","endParam","pageParam")
OPTIONS = dict(type=tuple(TYPES),kind=tuple(import_schema.KINDS),market=("TW","US"),
               timezone=ZONES,frequency=("手動","每日","每週","每月","每季"),
               auth=("none","api","bearer"),dateFormat=("iso","epoch"))
TEXT = ("name","purpose","symbol","url","terms","path",*PARAMS)
PAGE_NOTE = "一般網頁無法可靠擷取動態表格、登入內容或圖片。請改用公開資料網址，或下載 CSV／JSON 後手動匯入。"


def settings(raw):
    if not isinstance(raw,dict) or set(raw)-set(OPTIONS)-set(TEXT)-{"priority","interval"}:
        raise ValueError("來源設定含未知欄位，金鑰請只在手動測試時輸入")
    config={}
    for name,values in OPTIONS.items():
        value=raw.get(name,values[0])
        if value not in values:
            raise ValueError("請核對來源類型、市場與選項")
        config[name]=value
    for name in TEXT:
        value=raw.get(name,"")
        if not isinstance(value,str) or len(value)>(2048 if name in ("url","terms") else 100):
            raise ValueError("來源欄位過長或格式有誤")
        config[name]=value.strip()
    for name,default,limit in (("priority",10,999),("interval",60,86400)):
        number=raw.get(name,default)
        if type(number)!=int or not 1<=number<=limit:
            raise ValueError("優先序限 1 至 999，最短請求間隔限 1 至 86400 秒")
        config[name]=number
    if not config["name"] or not config["purpose"]:
        raise ValueError("請填來源名稱與用途")
    config["symbol"]=config["symbol"].upper()
    if config["symbol"] and (not re.fullmatch(r"[A-Z0-9^][A-Z0-9.^-]{0,19}",config["symbol"])
                             or ".." in config["symbol"]):
        raise ValueError("請核對文字代號")
    mode=config["type"]
    if mode=="local":
        for k in ("url","terms","path",*PARAMS):
            config[k]=""
        config["auth"]="none"
    else:
        url=source_http.endpoint(config["url"])
        if config["terms"]:
            source_http.endpoint(config["terms"])
        names=[config[k] for k in PARAMS if config[k]]
        if (any(not re.fullmatch(r"[a-zA-Z][\w.-]{0,39}",k) or source_http.credential_field(k)
                for k in names) or len(set(names))!=len(names)
                or set(names).intersection(k for k,v in parse_qsl(url.query,keep_blank_values=True))):
            raise ValueError("查詢參數須為不重複的公開欄名，請勿填金鑰參數")
        if config["symbolParam"] and not config["symbol"]:
            raise ValueError("設定代號參數時請填標的代號")
        if mode=="feed" and config["kind"]!="news":
            raise ValueError("RSS／Atom 請選新聞與事件")
        if config["path"] and (mode not in ("api","json") or not re.fullmatch(
                r"[\w-]+(?:\.[\w-]+){0,7}",config["path"])):
            raise ValueError("JSON 資料路徑可填 data.rows 等物件欄名")
    transfer_catalog.check_text(catalog.encode(config))
    return config


def build_url(cfg,data):
    params={}
    if cfg["symbolParam"]:
        params[cfg["symbolParam"]]=cfg["symbol"]
    if cfg["pageParam"]:
        page=data.get("page",1)
        if type(page)!=int or not 1<=page<=100000:
            raise ValueError("請指定有效頁碼")
        params[cfg["pageParam"]]=page
    days={}
    for k in ("start","end"):
        name=cfg[k+"Param"]
        if not name:
            continue
        value=data.get(k)
        try:
            day=date.fromisoformat(value)
            if day.isoformat()!=value or not 1900<=day.year<=2200:
                raise ValueError
        except (TypeError,ValueError):
            raise ValueError("請指定參數對應的有效日期") from None
        days[k]=value
        if cfg["dateFormat"]=="epoch":
            clock=time.min if k=="start" else time(23,59,59)
            value=int(datetime.combine(day,clock,ZoneInfo(cfg["timezone"])).timestamp())
        params[name]=value
    if days.get("start","")>days.get("end","9999"):
        raise ValueError("起日不得晚於迄日")
    url=cfg["url"]
    return url+(("&" if "?" in url else "?")+urlencode(params) if params else "")


def download(cfg,data):
    if cfg["type"]=="page":
        raise ValueError(PAGE_NOTE)
    url=build_url(cfg,data)
    key=data.get("apiKey","")
    if not isinstance(key,str) or cfg["auth"]=="none" and key:
        raise ValueError("此來源未設定金鑰驗證")
    payload=source_http.fetch(url,key,cfg["auth"])
    try:
        text=payload.decode("utf-8-sig")
        if text.lstrip().lower().startswith(("<!doctype html","<html")):
            raise ValueError(PAGE_NOTE)
        if cfg["type"]=="feed":
            # Collection time is only local availability, never proof of historical access.
            entries=news_data.parse_feed(payload,cfg["name"],catalog.now())
            text=catalog.encode(entries)
        elif cfg["type"] in ("api","json"):
            obj=json.loads(text,object_pairs_hook=import_tables.unique)
            if cfg["path"]:
                for part in cfg["path"].split("."):
                    obj=obj[part]
                if not isinstance(obj,list):
                    raise ValueError("資料路徑未指向 JSON 陣列")
            # Check decoded strings too, including JSON escape sequences.
            if key and key in unquote(str(obj)):
                raise ValueError("回應包含憑證，已捨棄資料")
            if cfg["path"]:
                text=catalog.encode(obj)
    except (ParseError,TypeError,UnicodeError,KeyError,json.JSONDecodeError):
        raise ValueError("回傳格式、UTF-8 編碼或 JSON 資料路徑已變動，請重新核對") from None
    if key and key in unquote(text):
        raise ValueError("回應包含憑證，已捨棄資料")
    return "source."+("csv" if cfg["type"]=="csv" else "json"),text
