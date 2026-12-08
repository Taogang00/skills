#!/usr/bin/env python3
"""把 Java 源码里的 @XxlJob 任务幂等注册到 XXL-JOB 2.2 Admin。

流程：读取配置 -> 扫描任务 -> 登录 Admin -> 检查/创建执行器 -> 检查/创建任务。
只创建不存在的对象，不修改已有对象；新建任务默认停止，避免误调度。
"""

from __future__ import annotations

import argparse
import getpass
import http.cookiejar
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SUCCESS_CODE = 200
XXLJOB_ANNOTATION = re.compile(r'@XxlJob\s*\(\s*"([^"]+)"\s*\)')
JAVADOC_BLOCK = re.compile(r'/\*\*([\s\S]*?)\*/')
AUTHOR_TAG = re.compile(r'@author\s+(\S+)')


@dataclass(frozen=True)
class JobDefinition:
    handler: str
    description: str
    author: str
    cron: str
    source: Path


class AdminError(RuntimeError):
    pass


def load_properties(path: Path) -> dict[str, str]:
    props: dict[str, str] = {}
    if not path.is_file():
        return props
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or line.startswith("!"):
            continue
        if "=" in line:
            key, value = line.split("=", 1)
        elif ":" in line:
            key, value = line.split(":", 1)
        else:
            continue
        props[key.strip()] = value.strip()
    return props


def resolve_placeholders(value: str, props: dict[str, str]) -> str:
    result = value
    for _ in range(10):
        updated = re.sub(
            r"\$\{([^}]+)\}",
            lambda match: props.get(match.group(1), match.group(0)),
            result,
        )
        if updated == result:
            break
        result = updated
    return result.strip()


def read_runtime_config(resources: Path, profile: str) -> dict[str, str]:
    props: dict[str, str] = {}
    for name in ("application.properties", f"application-{profile}.properties"):
        props.update(load_properties(resources / name))
    return props


def first_meaningful_line(javadoc: str) -> str:
    for raw_line in javadoc.splitlines():
        line = raw_line.strip().lstrip("*").strip()
        if line and not line.startswith("@"):
            return line
    return ""


def class_javadoc(source_text: str) -> str:
    for match in JAVADOC_BLOCK.finditer(source_text):
        if AUTHOR_TAG.search(match.group(1)):
            return match.group(1)
    return ""


def derive_cron(text: str) -> str | None:
    minutes = re.search(r"每\s*(\d+)\s*分钟", text)
    if minutes:
        interval = int(minutes.group(1))
        if 0 < interval < 60:
            return f"0 0/{interval} * * * ?"
    daily = re.search(r"每天\s*(\d{1,2}):(\d{2})", text)
    if daily:
        hour, minute = (int(part) for part in daily.groups())
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return f"0 {minute} {hour} * * ?"
    return None


def load_defaults(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise AdminError(f"任务默认配置必须是 JSON 对象: {path}")
    return data


def collect_jobs(job_dir: Path, defaults: dict[str, Any], fallback_author: str) -> tuple[list[JobDefinition], list[str]]:
    jobs: list[JobDefinition] = []
    errors: list[str] = []
    for source in sorted(job_dir.glob("*.java")):
        text = source.read_text(encoding="utf-8", errors="replace")
        handlers = XXLJOB_ANNOTATION.findall(text)
        if not handlers:
            continue
        javadoc = class_javadoc(text)
        raw_description = first_meaningful_line(javadoc)
        description = re.split(r"[（(：:]", raw_description)[0].strip()
        author_match = AUTHOR_TAG.search(javadoc)
        author_from_source = author_match.group(1) if author_match else ""
        for handler in handlers:
            override = defaults.get(handler, {})
            if isinstance(override, str):
                override = {"cron": override}
            if not isinstance(override, dict):
                errors.append(f"{handler}: 默认配置格式错误（应为 cron 字符串或对象）")
                continue
            cron = str(override.get("cron") or "").strip() or derive_cron(raw_description)
            if not cron:
                errors.append(
                    f"{handler}: 无法确定 cron，请在 {source.name} 注释中写“每 N 分钟/每天 HH:mm”"
                    "或在 job-defaults.json 中补充"
                )
                continue
            job_description = str(override.get("description") or description or handler)
            job_author = str(override.get("author") or author_from_source or fallback_author)
            jobs.append(JobDefinition(handler, job_description, job_author, cron, source))
    if not jobs and not errors:
        errors.append(f"未在 {job_dir} 找到 @XxlJob 任务")
    return jobs, errors


class AdminClient:
    def __init__(self, base_url: str, username: str, password: str, timeout: int):
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.timeout = timeout
        cookie_jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookie_jar))

    def _post_json(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}/{path.lstrip('/')}"
        data = urllib.parse.urlencode(params, encoding="utf-8").encode("utf-8")
        request = urllib.request.Request(
            url,
            data=data,
            method="POST",
            headers={
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                "Accept": "application/json, text/plain, */*",
            },
        )
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                body = response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")
            raise AdminError(f"{path} 返回 HTTP {exc.code}: {body[:200]}") from exc
        except urllib.error.URLError as exc:
            raise AdminError(f"无法访问 {url}: {exc.reason}") from exc
        try:
            result = json.loads(body)
        except json.JSONDecodeError as exc:
            hint = "，可能未登录或 admin 地址不对" if "<html" in body.lower() else ""
            raise AdminError(f"{path} 返回的不是 JSON{hint}: {body[:200]}") from exc
        if not isinstance(result, dict):
            raise AdminError(f"{path} 返回格式异常: {body[:200]}")
        return result

    def login(self) -> None:
        result = self._post_json(
            "/login",
            {"userName": self.username, "password": self.password, "ifRemember": "on"},
        )
        check_return(result, "登录 Admin")

    def find_group(self, appname: str) -> dict[str, Any] | None:
        result = self._post_json(
            "/jobgroup/pageList",
            {"start": 0, "length": 100, "appname": appname, "title": ""},
        )
        records = result.get("data") or []
        if not isinstance(records, list):
            raise AdminError("执行器列表返回格式异常")
        for record in records:
            if isinstance(record, dict) and record.get("appname") == appname:
                return record
        return None

    def create_group(self, appname: str, title: str) -> None:
        result = self._post_json(
            "/jobgroup/save",
            {"appname": appname, "title": title, "addressType": 0, "addressList": ""},
        )
        check_return(result, "创建执行器")

    def find_job(self, group_id: int, handler: str) -> dict[str, Any] | None:
        result = self._post_json(
            "/jobinfo/pageList",
            {
                "start": 0,
                "length": 100,
                "jobGroup": group_id,
                "triggerStatus": -1,
                "jobDesc": "",
                "executorHandler": handler,
                "author": "",
            },
        )
        records = result.get("data") or []
        if not isinstance(records, list):
            raise AdminError("任务列表返回格式异常")
        for record in records:
            if isinstance(record, dict) and record.get("executorHandler") == handler:
                return record
        return None

    def validate_cron(self, cron: str) -> None:
        result = self._post_json("/jobinfo/nextTriggerTime", {"cron": cron})
        check_return(result, f"校验 cron [{cron}]")

    def create_job(self, job: JobDefinition, group_id: int, start: bool) -> str:
        result = self._post_json(
            "/jobinfo/add",
            {
                "jobGroup": group_id,
                "jobCron": job.cron,
                "jobDesc": job.description,
                "author": job.author,
                "alarmEmail": "",
                "executorRouteStrategy": "FIRST",
                "executorHandler": job.handler,
                "executorParam": "",
                "executorBlockStrategy": "SERIAL_EXECUTION",
                "executorTimeout": 0,
                "executorFailRetryCount": 0,
                "glueType": "BEAN",
                "glueSource": "",
                "glueRemark": "",
                "childJobId": "",
                "triggerStatus": 1 if start else 0,
            },
        )
        check_return(result, f"创建任务 [{job.handler}]")
        return str(result.get("content") or "")


def check_return(result: dict[str, Any], action: str) -> None:
    if result.get("code") != SUCCESS_CODE:
        raise AdminError(f"{action}失败: code={result.get('code')}, msg={result.get('msg')}")


def read_credentials(args: argparse.Namespace) -> tuple[str, str]:
    username = args.username
    password = args.password
    if not username:
        try:
            username = input("Admin 用户名: ")
        except EOFError:
            username = ""
    if not password:
        try:
            password = getpass.getpass("Admin 密码: ")
        except EOFError:
            password = ""
    if not username or not password:
        raise AdminError(
            "缺少 Admin 凭据：请先向用户询问本次 XXL-JOB Admin 的用户名和密码，"
            "再通过 --username / --password 传入；脚本不读取环境变量。"
        )
    return username, password


def connect(admin_urls: list[str], username: str, password: str, timeout: int) -> AdminClient:
    failures: list[str] = []
    for admin_url in admin_urls:
        client = AdminClient(admin_url, username, password, timeout)
        try:
            client.login()
            print(f"已登录 XXL-JOB Admin: {admin_url}")
            return client
        except AdminError as exc:
            failures.append(f"{admin_url}: {exc}")
    raise AdminError("Admin 登录失败:\n  " + "\n  ".join(failures))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="幂等注册 XXL-JOB 执行器与 Bean 任务")
    parser.add_argument(
        "--job-dir",
        required=True,
        help="Java 任务源码目录，例如 .../yzsp-parking-mall-job/src/main/java/com/guanwei/parking/mall/job",
    )
    parser.add_argument(
        "--resources",
        required=True,
        help="任务模块 resources 目录，用于读取 application*.properties",
    )
    parser.add_argument("--profile", default="dev", help="Spring profile，默认 dev")
    parser.add_argument("--admin-url", help="覆盖 Admin 地址，多个地址用逗号分隔")
    parser.add_argument("--appname", help="覆盖执行器 appname")
    parser.add_argument("--executor-title", help="新建执行器显示名称，默认等于 appname")
    parser.add_argument("--author", default="admin", help="任务负责人兜底值，默认 admin")
    parser.add_argument(
        "--job-defaults",
        default=str(Path(__file__).resolve().parent.parent / "assets" / "job-defaults.json"),
        help="任务 cron 等默认值配置",
    )
    parser.add_argument("--username", help="本次要注册的 XXL-JOB Admin 用户名（由使用者提供）")
    parser.add_argument("--password", help="本次要注册的 XXL-JOB Admin 密码（由使用者提供，脚本不读取环境变量）")
    parser.add_argument("--timeout", type=int, default=15, help="HTTP 超时秒数，默认 15")
    parser.add_argument("--dry-run", action="store_true", help="只扫描和打印计划，不连接 Admin")
    parser.add_argument("--start", action="store_true", help="新建任务后立即启动；默认创建后保持停止")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    job_dir = Path(args.job_dir).expanduser().resolve()
    resources = Path(args.resources).expanduser().resolve()
    if not job_dir.is_dir():
        print(f"任务源码目录不存在: {job_dir}", file=sys.stderr)
        return 2
    if not resources.is_dir():
        print(f"resources 目录不存在: {resources}", file=sys.stderr)
        return 2

    props = read_runtime_config(resources, args.profile)
    admin_raw = args.admin_url or resolve_placeholders(
        props.get("guanwei.xxljob.admin.addresses", ""), props
    )
    admin_urls = [url.strip() for url in admin_raw.split(",") if url.strip()]
    appname = args.appname or resolve_placeholders(
        props.get("guanwei.xxljob.executor.appname", ""), props
    )
    if not appname or "${" in appname:
        print("无法确定执行器 appname，请用 --appname 指定", file=sys.stderr)
        return 2

    defaults = load_defaults(Path(args.job_defaults).expanduser().resolve())
    jobs, errors = collect_jobs(job_dir, defaults, args.author)
    if errors:
        for error in errors:
            print(f"[错误] {error}", file=sys.stderr)
        return 2

    print(f"执行器 appname: {appname}")
    print(f"扫描到任务 {len(jobs)} 个:")
    for job in jobs:
        print(f"  - {job.handler} | {job.cron} | {job.description} | {job.author}")

    if args.dry_run:
        print(f"Admin 地址: {admin_urls or '(配置中未找到)'}")
        print("dry-run 完成，未连接 Admin。")
        return 0

    if not admin_urls:
        print("无法确定 Admin 地址，请用 --admin-url 指定", file=sys.stderr)
        return 2

    try:
        username, password = read_credentials(args)
        client = connect(admin_urls, username, password, args.timeout)

        group = client.find_group(appname)
        if group:
            group_id = int(group["id"])
            print(f"执行器已存在: {appname} (id={group_id})")
        else:
            client.create_group(appname, args.executor_title or appname[:12])
            group = client.find_group(appname)
            if group is None:
                raise AdminError("执行器创建后未查到，请检查 Admin 权限")
            group_id = int(group["id"])
            print(f"执行器已创建: {appname} (id={group_id})")

        created = 0
        skipped = 0
        failed = 0
        for job in jobs:
            try:
                if client.find_job(group_id, job.handler):
                    print(f"跳过（已存在）: {job.handler}")
                    skipped += 1
                    continue
                client.validate_cron(job.cron)
                job_id = client.create_job(job, group_id, args.start)
                state = "启动" if args.start else "停止"
                print(f"已创建: {job.handler} (id={job_id}, 状态={state})")
                created += 1
            except AdminError as exc:
                print(f"[失败] {job.handler}: {exc}", file=sys.stderr)
                failed += 1

        print(f"完成: 新建 {created}，跳过 {skipped}，失败 {failed}")
        return 1 if failed else 0
    except AdminError as exc:
        print(f"[失败] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
