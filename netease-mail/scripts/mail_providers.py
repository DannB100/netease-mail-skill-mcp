"""Shared NetEase-only routing. Account domains are never used as network destinations."""

import re
from dataclasses import dataclass

from mail_reader import MailError


@dataclass(frozen=True)
class Provider:
    label: str
    imap_host: str
    smtp_host: str
    smtp_port: int
    imap_port: int = 993


STUDENT_DOMAIN = "stu.shmtu.edu.cn"
PERSONAL = {
    domain: Provider(domain, f"imap.{domain}", f"smtp.{domain}", 465)
    for domain in ("163.com", "126.com", "yeah.net", "vip.163.com", "vip.126.com", "188.com")
}
# Historical VIP alias. Use the published 188 endpoints, never a guessed TLS hostname.
PERSONAL["vip.188.com"] = PERSONAL["188.com"]
PROFILES = {
    "qiye": Provider("网易企业 / 高校 · 通用", "imap.qiye.163.com", "smtp.qiye.163.com", 994),
    "qiye-hz": Provider("网易企业 / 高校 · 杭州", "imaphz.qiye.163.com", "smtphz.qiye.163.com", 994),
    "qiye-hw": Provider("网易企业 · 海外", "hwimap.qiye.163.com", "hwsmtp.qiye.163.com", 994),
    "ym": Provider("网易免费企业邮 · 域名邮", "imap.ym.163.com", "smtp.ym.163.com", 994),
}


def address(value):
    if isinstance(value, str) and len(value) <= 254:
        local, _, domain = value.partition("@")
        if (
            re.fullmatch(r"[a-zA-Z0-9_+.-]{1,64}", local)
            and not local.startswith(".")
            and not local.endswith(".")
            and ".." not in local
            and "." in domain
            and all(
                re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", part)
                for part in domain.split(".")
            )
        ):
            return local + "@" + domain.lower()
    raise MailError("请逐项提供完整的邮箱地址，不含显示名、逗号或换行。")


def resolve(email, profile="auto"):
    domain = address(email).split("@")[1]
    if not isinstance(profile, str) or (profile != "auto" and profile not in PROFILES):
        raise MailError("请选择预设的网易邮箱服务。")
    if domain in PERSONAL:
        if profile != "auto":
            raise MailError("网易个人和 VIP 邮箱请选择自动识别。")
        return PERSONAL[domain]
    if profile != "auto":
        return PROFILES[profile]
    if domain == STUDENT_DOMAIN:
        return PROFILES["qiye-hz"]
    raise MailError("请核对完整地址。企业或高校自定义域名请按网页版客户端设置选择对应的网易服务器。")
