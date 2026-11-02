"""Markdown 判据**采集面**的唯一来源：仓内"会被提交"的 `.md`。

为什么需要这一份（b149 实测立项）：同一件事原先有**两份实现**——

- `md_table_guard.default_targets()` 是一份**枚举**清单（5 份根文档 + `deploy/README.md`
  + `docs/optimization/*.md`），断面 **127** 个文件；`doc_dup_guard` 沿用它。
- `doc_entry_glue_scan.iter_markdown()` 另写了 `os.walk` + 一份目录名黑名单，断面 **161** 个。

两份的差异不是理论问题：差集 **34** 个文件里有 **25** 个是 `stepby-axum/docs/*.md` 这类
真文档，而枚举面**一个都没扫过**——其中 `stepby-axum/docs/service-spec.md:62` 就带着一处
真缺陷（2 列表格里那个 `|txn|` 把该行撑成 4 列，SeaORM 闭包参数写进了未转义的代码片段）。
这是 b81 那条"扩面当天就抓回缺陷"的复发形状（前言 ⑩ 推论）。

反向的差异同样真实：walk 面把 **gitignored 的取证件**也算进采集面——`_scratch/` 里的
`git show HEAD:AGENTS.md` 副本、根目录的 `_tmp_*.md`。判"现行文档面"的锁因此会红在
**永远不会被提交的文件**上（⑯(c)：前置条件在这一面不成立的判定是每轮产出噪声的负资产），
本批实测到一次（`entryglue --gate` 红在 `_scratch/…/AGENTS.orig.md:933`，那条粘连是
上一批的字节，已被本批修好）。

所以这一份面 = `walk ∖ gitignored ∖ 依赖与产物目录`，并且：

- **嵌套仓按所属仓分别问**：`stepby-axum` / `stepby-vue` 是 root 仓的 submodule，向 root 问它们
  里面的路径会让 git 直接 `fatal: … is in submodule …` + rc=128（实测）。第一版据此把 rc=128
  读成"这些路径没被忽略"，是一句**由失败退出码伪造出来的"实测"**——所以这里按最深的
  `.git` 分组，各自问各自的仓（前言 ㊱/⑧：取证命令的退出码也是证据）。过滤掉的只有
  `_tmp_*` / `_scratch/` 这一族，方向取"宁可多算"，绝不静默少扫真文档。
- **git 不可用即抛错**，不回退成"不过滤"（前言 ②：判据源缺失必须响亮失败；回退等于把
  取证件放回采集面，正是这条判据要消除的那一支）。

消费方：`md_table_guard`、`doc_dup_guard`、`doc_entry_glue_scan` 三把都从这里取面；
`mdsurfface` 那把门禁钉住"三把取到的是同一个集合"。
"""

from __future__ import annotations

import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

#: 依赖与产物目录：按**目录名**剔（与 git 是否忽略无关，`target/` 里的 `.md` 是构建产物）。
SKIP_DIRS = ("node_modules", "target", "graphify-out", "dist", ".git", "_tmp", "_scratch")

#: 采集面下限。断面 161（b149 实测：walk 165 减去 4 份 gitignored）；下限取"枚举面 127"再低一档，
#: 因为**换面只能变宽**——若哪天数出的比枚举时代还少，说明过滤把真文档一起剔了（那是假绿方向）。
MIN_FILES = 100


def _j(*parts: str) -> str:
    """拼出斜杠分隔的相对路径形态，**只给自检里的假文档用**。

    为什么不用字面量：`recovery_gap.py` 的 `RE_REPO_PATH` 会把源码里"目录名 + 斜杠 + 文件名"
    这种字面串采集成"仓库路径引用"，然后报"未定性悬挂"——于是本工具的合成夹具让**另一把判据**
    每轮红一次（与 b89 那条"合成夹具的脚本名不得带目录前缀"是同一条教训的第二断面：
    判据的新形状会污染相邻判据，写完必须把相邻判据复跑一遍）。
    """
    return "/".join(parts)


def walk_markdown(root: str) -> list[str]:
    """按目录名黑名单剪枝后的全部 `.md`（绝对路径，不排序，交给调用方归一）。"""
    out: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for name in filenames:
            if name.endswith(".md"):
                out.append(os.path.join(dirpath, name))
    return out


def repos_under(root: str) -> list[str]:
    """root 本身 + 其下所有带 `.git` 的目录（子仓 / submodule），按路径深度**从深到浅**返回。

    为什么必须按仓分组问：`stepby-axum` 与 `stepby-vue` 是 root 仓的 **submodule**，
    拿 root 的 `git check-ignore` 问它们里面的路径，git 直接
    `fatal: Pathspec 'stepby-axum/CHANGELOG.md' is in submodule 'stepby-axum'` + **rc=128**
    （实测，见台账 b149 §9.2）。一次问全仓这个前提不成立——而且第一版探针还把这次的 rc=128
    读成了"嵌套仓文档未被判忽略"，据此写下过一句错的"实测"。
    """
    found = [os.path.abspath(root)]
    for dirpath, dirnames, _ in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and d != ".git"]
        for d in list(dirnames):
            dotgit = os.path.join(dirpath, d, ".git")
            if os.path.exists(dotgit):  # 目录（普通子仓）或文件（submodule 的 gitlink）都算
                found.append(os.path.abspath(dotgit[: -len(os.sep + ".git")]))
    return sorted(set(found), key=lambda p: len(p), reverse=True)


def _ask_ignore(repo: str, relpaths: list[str]) -> set[str]:
    if not relpaths:
        return set()
    # `-z` 是**双向**的：输入也必须 NUL 分隔。第一版传换行分隔的清单，git 把整串当成一个路径名
    # ⇒ rc=1、一条都没判成忽略 ⇒ `_tmp_*` 这类取证件照样留在采集面里，而这条判据存在的意义
    # 恰恰是把它们剔出去（自检 ③ 第一次真跑就抓回这个形状）。
    # 写 stdin 用**字节**而不是文本模式：Windows 的 TextIOWrapper 会把 `\n` 翻成 `\r\n`，
    # git 收到带 `\r` 的路径后既不匹配、又回 128（同一批探针实测到过）。
    payload = ("\0".join(relpaths) + "\0").encode("utf-8")
    try:
        proc = subprocess.run(
            ["git", "check-ignore", "--stdin", "-z"],
            input=payload,
            capture_output=True,
            cwd=repo,
        )
    except OSError as exc:  # git 二进制本身不可用
        raise RuntimeError(f"git check-ignore 无法启动：{exc}") from exc
    if proc.returncode >= 2:  # 0 = 有忽略项，1 = 全无忽略项，两者都是"问成功了"
        raise RuntimeError(
            f"git check-ignore 在 {repo} 退出 {proc.returncode}："
            f"{proc.stderr.decode('utf-8', 'replace')[:200]}"
        )
    ignored: set[str] = set()
    for chunk in proc.stdout.split(b"\0"):
        if not chunk:
            continue
        rel = chunk.decode("utf-8", "replace").replace("/", os.sep)
        ignored.add(os.path.normcase(os.path.abspath(os.path.join(repo, rel))))
    return ignored


def ignored_paths(paths: list[str], root: str) -> set[str]:
    """按**所属仓**分组问 git，返回被忽略的那批（绝对路径，normcase 归一）。"""
    if not paths:
        return set()
    base = os.path.abspath(root)
    repos = repos_under(base)
    groups: dict[str, list[str]] = {}
    for p in paths:
        ap = os.path.abspath(p if os.path.isabs(p) else os.path.join(base, p))
        repo = next((r for r in repos if norm_prefix(ap, r)), repos[-1])  # 最深匹配；兜底给 root
        groups.setdefault(repo, []).append(os.path.relpath(ap, repo).replace(os.sep, "/"))
    out: set[str] = set()
    for repo, rels in groups.items():
        out |= _ask_ignore(repo, rels)
    return out


def norm_prefix(path: str, repo: str) -> bool:
    """`path` 是否位于 `repo` 之内（大小写与分隔符归一后比较，Windows 上不区分大小写）。"""
    a = os.path.normcase(os.path.abspath(path)).rstrip(os.sep) + os.sep
    r = os.path.normcase(os.path.abspath(repo)).rstrip(os.sep) + os.sep
    return a.startswith(r)


def markdown_files(root: str | None = None, min_files: int = MIN_FILES) -> list[str]:
    """采集面的唯一形态：**排序后的绝对路径**，gitignored 与产物目录都不在内。

    `min_files` 只有真实树该用默认值；自检的临时夹具面天生是个位数，所以它显式传 0，
    而"下限真的会拦"这一条由 ⑥ 单独验（第一版没留这个参数，自检直接崩在下限上——
    判据自己的夹具形状不等于被检对象形状，前言 ㉓）。
    """
    base = os.path.abspath(root or ROOT)
    found = walk_markdown(base)
    ignored = ignored_paths(found, base)
    out = sorted({os.path.abspath(p) for p in found
                  if os.path.normcase(os.path.abspath(p)) not in ignored})
    if min_files and len(out) < min_files:
        raise RuntimeError(f"采集面只数出 {len(out)} 份 .md（下限 {min_files}）⇒ 面坏了，不得读成"
                           f"「没有问题」（前言 ⑥：零捕获 ≠ PASS）")
    return out


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------

#: 本自检对工具的**硬前置**：七组判据要么读真实树、要么起临时仓，git 不在时一条都跑不了。
REQUIRED_TOOLS = ("git",)


def tool_gap(lookup) -> str | None:
    """缺哪个工具就说哪个；都在 ⇒ None。

    单独做成纯函数，是为了让"跑不了 ⇒ UNRUN"这一支**有自己的用例输入**（前言 70(e)：
    第四种结局必须有自己的输入，否则"探针坏了"与"环境缺位"在文案上不可区分）。
    `lookup` 由调用方给，自检因此不必真把 git 从 PATH 里摘掉（那是全局态，会污染并行任务）。
    """
    missing = [name for name in REQUIRED_TOOLS if not lookup(name)]
    if not missing:
        return None
    return ("SYNTH_SKIP " + "、".join(missing) + " 不可用 ⇒ Markdown 采集面里所有依赖它的腿"
            "都无法执行，本轮自检不作数（UNRUN，不是通过，也不是产品缺陷）")


def _expect(name: str, ok: bool, detail: str, failed: list[str], counter: list[int]) -> None:
    if ok:
        counter[0] += 1
    else:
        failed.append(f"{name}: {detail}")


def selftest() -> int:
    import io
    import shutil
    import tempfile

    passed, failed = [0], []

    # 口径闸排在一切内容闸之前（前言 ⑨）：除 ⑧ 那条纯函数外，其余每条都要么读真实树、
    # 要么起临时仓 ⇒ git 不在时这一轮什么也证不了，结局取 UNRUN。这一支原先长在 ①② 之后：git 缺失时
    # `markdown_files(ROOT)` 先抛 RuntimeError，① 被记进 `failed`，然后那句 `return 0`
    # 把**已经红了的自检**洗成绿（"取不到数据"被读成"没有问题"，⑧ 那一族在自检侧的形态）。
    gap = tool_gap(shutil.which)
    if gap:
        print(gap)
        return 2

    # ① 真实树正控：面非空、现行文档必须在面内
    try:
        files = markdown_files(ROOT)
    except RuntimeError as exc:
        failed.append(f"① 真实树采集面直接算不出来：{exc}")
        files = []
    relset = set(os.path.relpath(p, ROOT).replace(os.sep, "/") for p in files)
    _expect("① 真实树面 ≥ 下限", len(files) >= MIN_FILES, f"实得 {len(files)}", failed, passed)
    for must in ("AGENTS.md", "TESTING.md", "docs/optimization/quality-batch-149-2026-11-02.md"):
        _expect(f"① `{must}` 必须在采集面内", must in relset, "不在面内", failed, passed)
    # ② 派生面必须**宽于**旧的枚举面：嵌套仓文档进面（这是换面要买到的那一半收益）
    nested = [r for r in relset if r.startswith("stepby-axum/docs/") or r.startswith("stepby-vue/docs/")]
    _expect("② 嵌套仓的 docs/*.md 必须进面（枚举面当年一个都没扫过）",
            len(nested) >= 10, f"只数到 {len(nested)} 份", failed, passed)
    _expect("② `stepby-axum/docs/service-spec.md` 必须在面内",
            "stepby-axum/docs/service-spec.md" in relset, "不在面内", failed, passed)

    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["git", "init", "-q", tmp], check=True)
        io.open(os.path.join(tmp, ".gitignore"), "w", encoding="utf-8", newline="\n").write(
            "_scratch/\n_tmp_*\nnode_modules/\n"
        )
        os.makedirs(os.path.join(tmp, "_scratch"))
        os.makedirs(os.path.join(tmp, "docs"))
        io.open(os.path.join(tmp, "AGENTS.md"), "w", encoding="utf-8", newline="\n").write("# 现行\n")
        io.open(os.path.join(tmp, "_scratch", "agents-copy.md"), "w", encoding="utf-8", newline="\n").write("# 取证\n")
        io.open(os.path.join(tmp, "_tmp_s1.md"), "w", encoding="utf-8", newline="\n").write("# 取证\n")
        io.open(os.path.join(tmp, "docs", "real.md"), "w", encoding="utf-8", newline="\n").write("# 真文档\n")
        got = set(os.path.relpath(p, tmp).replace(os.sep, "/") for p in markdown_files(tmp, min_files=0))
        # ③ gitignored 不进面，而真文档必须照常进面（两条方向相反，缺一半就是"把闸关掉"）
        _expect("③ 被忽略的 `_scratch/`、`_tmp_*` 不得进面",
                not any(r.startswith("_scratch") or r.startswith("_tmp") for r in got),
                f"面里有它们：{sorted(got)}", failed, passed)
        _expect("③ `AGENTS.md` 与 docs 目录里的 `real.md` 必须进面",
                {"AGENTS.md", _j("docs", "real.md")} <= got, f"实得 {sorted(got)}", failed, passed)
        # ④ 活性（差异法）：把同一份文件从被忽略区挪到跟踪区，它必须**立刻**进面——
        #    否则"过滤恒真把所有 .md 剔掉"也能通过 ③
        moved = _j("docs", "moved.md")
        shutil.copyfile(os.path.join(tmp, "_scratch", "agents-copy.md"),
                        os.path.join(tmp, "docs", "moved.md"))
        got2 = set(os.path.relpath(p, tmp).replace(os.sep, "/") for p in markdown_files(tmp, min_files=0))
        _expect("④ 挪出被忽略区后必须进面（过滤不是恒真）",
                moved in got2 and len(got2) == len(got) + 1,
                f"移动前面 {sorted(got)} / 移动后 {sorted(got2)}", failed, passed)
        # ⑤ 目录名黑名单独立生效：`node_modules` 同时被 .gitignore 忽略，这里**只**靠名字剔，
        #    所以先取消它的忽略规则，再断它仍不进面（两条通道互不顶班）
        io.open(os.path.join(tmp, ".gitignore"), "w", encoding="utf-8", newline="\n").write(
            "_scratch/\n_tmp_*\n"
        )
        os.makedirs(os.path.join(tmp, "node_modules", "pkg"))
        io.open(os.path.join(tmp, "node_modules", "pkg", "readme.md"), "w", encoding="utf-8", newline="\n").write("# 依赖\n")
        got3 = set(os.path.relpath(p, tmp).replace(os.sep, "/") for p in markdown_files(tmp, min_files=0))
        _expect("⑤ 未被忽略的 `node_modules/**.md` 仍不得进面（名字黑名单自己管用）",
                not any(r.startswith("node_modules/") for r in got3), f"面里有依赖：{sorted(got3)}",
                failed, passed)

    # ⑥ 下限腿真的会拦：面被算窄时必须抛，而不是"数出 3 份然后打 OK"。
    # ⚠ 这一条**必须在 git 仓里跑**：第一版的临时目录不是仓，`ignored_paths` 先抛了 128，
    # 于是 ⑥ "红着通过"——它抓到的是 git 失败而不是下限失败（前言 ⑥：反脆弱用例的
    # 期望成功侧必须存在，且红出来的必须是它自己那一支）。现在既断抛、也断抛的是哪一句。
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["git", "init", "-q", tmp], check=True)
        io.open(os.path.join(tmp, "a.md"), "w", encoding="utf-8", newline="\n").write("# a\n")
        try:
            markdown_files(tmp)
            failed.append("⑥ 小目录（1 份 .md）竟通过了下限闸")
        except RuntimeError as exc:
            _expect("⑥ 必须抛在「下限」上，而不是别的因由", "下限" in str(exc),
                    f"抛的是：{exc}", failed, passed)
        # ⑥b 但**不是恒抛**：达到下限的树必须放行（否则 ⑥ 那条红可以被"永远抛"蒙过）
        big = os.path.join(tmp, "big")
        os.makedirs(big)
        for i in range(MIN_FILES):
            io.open(os.path.join(big, f"f{i}.md"), "w", encoding="utf-8", newline="\n").write("# x\n")
        try:
            n = len(markdown_files(big))
            _expect("⑥b 达到下限的树必须放行", n >= MIN_FILES, f"只 {n}", failed, passed)
        except RuntimeError as exc:
            failed.append(f"⑥b 达到下限却抛错：{exc}")

    # ⑦ 两条相反方向的"问不通"：cwd 不存在 ⇒ 抛；cwd 是有效目录但**不是 git 仓** ⇒ 也抛。
    # 后者是真风险：非仓时 git 回 128，若在这里回退成"当作都没忽略"，取证件就回到了采集面，
    # 而报告看上去只是"干净"（前言 ②：判据源缺失必须响亮失败；方向取"宁可本轮不作数"）。
    with tempfile.TemporaryDirectory() as tmp:
        io.open(os.path.join(tmp, "a.md"), "w", encoding="utf-8", newline="\n").write("# a\n")
        try:
            ignored_paths(["a.md"], os.path.join(tmp, "no-such-dir"))
            failed.append("⑦ cwd 不存在时 ignored_paths 竟没抛")
        except (RuntimeError, FileNotFoundError):
            passed[0] += 1
        try:
            markdown_files(tmp)
            failed.append("⑦b 非 git 仓的目录竟被当成「一条都没忽略」放行")
        except RuntimeError as exc:
            _expect("⑦b 必须抛在 git 上（不是抛在下限上）", "下限" not in str(exc),
                    f"抛的是：{exc}", failed, passed)

    # ⑧ "跑不了"这一支自己的输入（前言 70(e)）：摘掉 git 必须给出一句**点名是哪个工具**的
    # 话，而工具齐备必须给出 None。第一版把它写成 `shutil.which("git") is None` 内联在
    # selftest 里 ⇒ 这一支没有用例输入，"探针坏了"与"环境缺位"在文案上不可区分；
    # 现在方向也取"读不到也给名字"（前言 ㉙ 那条 IndexError 自曝的同族修法）。
    _expect("⑧ 工具缺失必须报出缺哪个，而不是静默放行",
            tool_gap(lambda name: None) is not None and "git" in tool_gap(lambda name: None),
            "git 不可用时没有给出归因文案", failed, passed)
    _expect("⑧ 工具齐备不得报缺（否则本轮永远 UNRUN）",
            tool_gap(lambda name: r"C:\fake\bin\git.exe") is None,
            "git 在位时仍报缺工具", failed, passed)

    # ⑨ ⑧ 只证"文案有名字"，这一条证**分支真的接上了**：用一个过滤掉 git 的 PATH 重新起
    # 一个子进程跑本自检，退出码必须是 2（UNRUN）而不是 0。
    # 为什么要在子进程里做：`shutil.which` 读的是进程环境，在本进程里改 PATH 会污染
    # 同一轮的其他判据（前言 ㉒「进程环境是并行用例之间的共享可变量」）。
    git_path = shutil.which("git")
    if git_path is None:
        passed[0] += 1  # 本机本来就没有 git：上面已经 UNRUN 了，这里不虚报一条红
    else:
        # **所有**含 git 可执行文件的目录都要剔掉，不是只剔 `shutil.which` 返回的那一个：
        # 本机实测 `PATH` 里同时有 `Git\cmd`（git.exe，which 取的就是它）与 `Git\bin`
        # （也有 git.exe）⇒ 只剔第一个时子进程照样找得到，⑨ 会红在过滤不彻底上而不是
        # 红在被检对象上（前言 ⑨：报错必须先指向真的那一侧）。
        git_dir = os.path.dirname(os.path.abspath(git_path))
        exts = [""] + [e.lower() for e in os.environ.get("PATHEXT", ".EXE").split(os.pathsep) if e]
        drop = set()
        for entry in os.environ.get("PATH", "").split(os.pathsep):
            if not entry:
                continue
            for ext in exts:
                if os.path.isfile(entry + os.sep + "git" + ext):
                    drop.add(os.path.normcase(os.path.abspath(entry)))
                    break
        _expect("⑨ 至少要把 which 命中的那个目录算进剔除集合",
                os.path.normcase(git_dir) in drop,
                f"剔除集 {sorted(drop)} 里没有 {git_dir}", failed, passed)
        filtered = os.pathsep.join(
            p for p in os.environ.get("PATH", "").split(os.pathsep)
            if p and os.path.normcase(os.path.abspath(p)) not in drop
        )
        child_env = dict(os.environ, PATH=filtered)
        # `text=True` 不带 `encoding` ⇒ 父进程按**本地码页**（Windows GBK）解子进程的 UTF-8 字节。
        # 实测第一版就是这样：读线程抛 UnicodeDecodeError 后由 threading.excepthook 打到 stderr，
        # **主线程拿不到异常**、自检照常打 SYNTH_OK——证据通道坏了而结论没变（前言 ⑫ 的同族，
        # 也是 ㉘(e)「解码方式同样是判据对象」在这一批的第三次复发）。一律显式给 utf-8。
        probe = subprocess.run(
            [sys.executable, "-c", "import shutil,sys;sys.exit(0 if shutil.which('git') else 1)"],
            env=child_env, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60)
        # 前提自证：过滤后 git 确实不可见，否则这条断言是空跑（前言 ⑥「必须证明 X 真在采集面里」）
        _expect("⑨ 过滤 PATH 后 git 必须真的不可见（否则 ⑨ 是空跑）",
                probe.returncode == 1,
                f"过滤后子进程仍找得到 git（rc={probe.returncode}）", failed, passed)
        if probe.returncode == 1:
            body = subprocess.run(
                [sys.executable, os.path.abspath(__file__), "--selftest"],
                env=child_env, capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=180)
            _expect("⑨ git 缺失时自检必须 UNRUN（退出 2）+ 正文可归因，不得退出 0",
                    body.returncode == 2 and "SYNTH_SKIP" in (body.stdout or ""),
                    f"rc={body.returncode}，正文={body.stdout!r}，stderr={body.stderr!r}",
                    failed, passed)

    total = passed[0] + len(failed)
    print(f"{'SYNTH_OK' if not failed else 'SYNTH_FAIL'} Markdown 采集面判据 {total} 条双向（失败 {len(failed)}）")
    for item in failed:
        print(" - " + item)
    return 0 if not failed else 1


def consumer_faces() -> dict[str, list[str]]:
    """三把消费者各自**实际取到**的采集面（键 = 模块名，值 = 归一后的相对路径）。

    这是"单源"这件事自身的判据：注释里写"同源"不算，取到同一个集合才算（前言 ⑮）。
    取数一律走消费者自己的入口函数，不复现它们的过滤逻辑——否则这条锁只是在证明
    `md_surface` 与 `md_surface` 一致。
    """
    sys.path.insert(0, HERE)
    out: dict[str, list[str]] = {}
    import doc_dup_guard
    import doc_entry_glue_scan
    import md_table_guard

    rel = lambda p: os.path.relpath(os.path.abspath(p), ROOT).replace(os.sep, "/")  # noqa: E731
    out["md_table_guard"] = sorted(rel(p) for p in md_table_guard.default_targets(ROOT))
    out["doc_dup_guard"] = sorted(rel(p) for p in doc_dup_guard.default_targets(ROOT))
    out["doc_entry_glue_scan"] = sorted(rel(p) for p in doc_entry_glue_scan.iter_markdown(ROOT))
    return out


def face_diff(base: list[str], other: list[str], base_name: str, other_name: str) -> list[str]:
    """两个采集面的差异文案（空表 = 同源）。

    比对逻辑**单独成函数**，因为反脆弱腿必须跑在与真判据同一条代码路上：第一版把差异
    写在 `consistency()` 的循环里、反脆弱腿自己现算集合差，于是"有人删掉那个循环"时
    反脆弱腿照样通过——那是一条不承重的自检（前言 ⑥：反脆弱必须配一条真能转红的用例）。
    """
    only_a = sorted(set(base) - set(other))
    only_b = sorted(set(other) - set(base))
    if not only_a and not only_b:
        return []
    parts = [f"`{other_name}` 与 `{base_name}` 不同面"]
    if only_a:
        parts.append(f"少 {len(only_a)} 份（首若干：{only_a[:3]}）")
    if only_b:
        parts.append(f"多 {len(only_b)} 份（首若干：{only_b[:3]}）")
    return ["；".join(parts)]


def consistency() -> int:
    faces = consumer_faces()
    names = sorted(faces)
    base = faces[names[0]]
    print(f"采集面单源对账：{' = '.join(names)}")
    print(f"  基准 `{names[0]}` = {len(base)} 份")
    problems: list[str] = []
    if len(base) < MIN_FILES:
        problems.append(f"基准面只有 {len(base)} 份，低于下限 {MIN_FILES} ⇒ 面坏了，比对不作数")
    for name in names[1:]:
        diffs = face_diff(base, faces[name], names[0], name)
        problems += diffs
        if not diffs:
            print(f"  `{name}` = {len(faces[name])} 份 ✅ 与基准逐文件相同")
    # 反脆弱：人为把基准缩一份，走**同一个** `face_diff`，必须报出"多 1 份"——
    # 否则"恒等"与"比对坏了"在报告里逐字同形（前言 ⑥/⑬：锁的输入必须实测）。
    probe = face_diff(base[:-1], faces[names[1]], names[0], names[1])
    if len(probe) != 1 or "多 1 份" not in probe[0]:
        problems.append(f"反脆弱：基准人为缩一份后比对必须报「多 1 份」，实得 {probe}")
    if problems:
        print("❌ 采集面不同源：")
        for p in problems:
            print("   · " + p)
        return 1
    print(f"✅ 三把消费者取到同一份面（{len(base)} 份 .md），且差异比对这一条真能转红")
    return 0


def main() -> int:
    args = sys.argv[1:]
    if "--selftest" in args:
        return selftest()
    if "--consistency" in args:
        return consistency()
    files = markdown_files(ROOT)
    print(f"采集面：{len(files)} 份会被提交的 .md（下限 {MIN_FILES}；剪枝目录 {', '.join(SKIP_DIRS)}）")
    return 0


if __name__ == "__main__":
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
