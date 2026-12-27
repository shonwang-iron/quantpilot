"""Manual, bounded public HTTPS reads. Resolve and validate each hop, then pin its address."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import http.client
import ipaddress
import math
import re
import socket
import ssl
import time
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit

from . import transfer_catalog

MAX_BYTES = 5*1024**2
SENSITIVE = re.compile(r"authorization|bearer|cookie|password|passwd|secret|token|signature|apikey|accesskey|privatekey|^key$|^sig$|^auth$")


class RateLimited(ValueError):
    def __init__(self, delay):
        self.delay = delay
        super().__init__(f"來源限流，至少等待 {delay} 秒後再手動測試")


def credential_field(name):
    return bool(SENSITIVE.search(re.sub("[^a-z0-9]", "", name.lower())))


def public(ip):
    addr = ipaddress.ip_address(ip)
    if addr.version == 6:
        if addr.ipv4_mapped or addr.sixtofour or addr.teredo or addr not in ipaddress.ip_network("2000::/3"):
            return False
    return addr.is_global and not (addr.is_multicast or addr.is_reserved or addr.is_loopback
                                   or addr.is_unspecified or addr.is_link_local or addr.is_private)


def endpoint(url):
    """Syntax only. Saving an offline profile must not trigger DNS or HTTP."""
    if (not isinstance(url,str) or not 1<=len(url)<=2048 or not url.isascii()
            or re.search(r"[\x00-\x20\x7f\\#]",url)):
        raise ValueError("請填不含片段、空白或反斜線的 HTTPS 網址，中文參數請先編碼")
    try:
        parsed=urlsplit(url)
        host=parsed.hostname
        valid=(parsed.scheme=="https" and parsed.port in (443,None) and host
               and not parsed.username and "@" not in parsed.netloc and "%" not in parsed.netloc)
    except ValueError:
        valid=False
    if not valid:
        raise ValueError("僅接受不含帳密、使用標準連接埠的 HTTPS 網址")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if (len(host)>253 or "." not in host or host.endswith((".local",".internal",".localhost",".lan",".home"))
                or not host.split(".")[-1].isalpha() or any(
                    not re.fullmatch("[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",part) for part in host.split("."))):
            raise ValueError("請指定公開網域名稱")
    else:
        if not public(host):
            raise ValueError("禁止連線本機、內部或非公開位址")
    decoded=unquote(unquote(url))
    transfer_catalog.check_text(decoded)
    if (re.search(r"[\x00-\x1f\x7f\\]",decoded) or
            any(credential_field(k) for k,v in parse_qsl(urlsplit(decoded).query,keep_blank_values=True))):
        raise ValueError("網址不可夾帶金鑰、簽章或登入參數")
    return parsed


def address(host):
    answers = socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)
    if not answers or any(not public(a[4][0]) for a in answers):
        raise ValueError("DNS 回傳非公開位址，已停止連線")
    return answers[0][4][0]


def retry_seconds(value):
    try:
        if value and value.strip().isdigit():
            return max(1,int(value.strip()[:10]))
        return max(1, math.ceil((parsedate_to_datetime(value)-datetime.now(timezone.utc)).total_seconds()))
    except (TypeError,AttributeError,ValueError,OverflowError):
        return 60


def request(parsed, ip, headers, deadline):
    # Keep the hostname for certificate validation and Host, never resolve it a second time.
    host = parsed.hostname
    timeout = max(.1,min(10,deadline-time.monotonic()))
    context = ssl.create_default_context()
    conn = http.client.HTTPSConnection(host,443,timeout=timeout,context=context)
    try:
        with socket.create_connection((ip,443),timeout=timeout) as sock:
            conn.sock=context.wrap_socket(sock,server_hostname=host)
        target = (parsed.path or "/")+("?"+parsed.query if parsed.query else "")
        conn.request("GET",target,headers=headers)
        with conn.getresponse() as response:
            if response.status in (301,302,303,307,308):
                return response.getheader("Location") or "", None
            if response.status==429:
                raise RateLimited(retry_seconds(response.getheader("Retry-After")))
            if response.status!=200:
                raise ValueError(f"來源回應 HTTP {response.status}，請核對權限或選用備援")
            if response.getheader("Content-Encoding","identity").lower()!="identity":
                raise ValueError("請使用未壓縮的資料來源")
            if response.headers.get_content_type() in ("text/html","application/xhtml+xml"):
                raise ValueError("一般網頁無法可靠對應欄位，請改用資料網址或下載後手動匯入")
            raw=bytearray()
            while True:
                if time.monotonic()>deadline:
                    raise ValueError("來源讀取逾時")
                part=response.read1(65536)
                if not part:
                    break
                raw.extend(part)
                if len(raw)>MAX_BYTES:
                    raise ValueError("公開來源每頁上限 5 MiB，請縮小日期區間或分頁")
            if response.length:
                raise ValueError("回應未完整傳送，請稍後重新測試")
            return None, bytes(raw)
    finally:
        conn.close()


def fetch(url, key="", auth="none"):
    if auth not in ("none","bearer","api") or (auth!="none" and (
            not isinstance(key,str) or not re.fullmatch(r"[!-~]{1,1024}",key))):
        raise ValueError("請輸入本次測試的有效金鑰")
    headers = {"User-Agent":"QuantPilot-Manual-Import/1.0","Accept-Encoding":"identity"}
    if auth=="api":
        headers["X-API-Key"]=key
    elif auth=="bearer":
        headers["Authorization"]="Bearer "+key
    deadline = time.monotonic()+25
    try:
        original = endpoint(url)
        for _ in range(4):
            parsed = endpoint(url)
            if parsed.hostname!=original.hostname and auth!="none":
                raise ValueError("帶憑證請求不得跨網域重新導向")
            ip=address(parsed.hostname)
            if time.monotonic()>=deadline:
                raise ValueError("來源連線逾時")
            location,payload=request(parsed,ip,headers,deadline)
            if location is None:
                if key and key.encode() in payload:
                    raise ValueError("回應包含憑證，已捨棄資料")
                return payload
            if not location or (key and key in unquote(location)):
                raise ValueError("重新導向無效或含憑證")
            url=urljoin(url,location)
        raise ValueError("重新導向次數過多")
    except (OSError, http.client.HTTPException, UnicodeError):
        raise ValueError("無法完成 HTTPS 連線，請核對網路、憑證與公開網址") from None
