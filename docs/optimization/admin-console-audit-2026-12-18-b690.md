# b690：M4 外部 MQ 真实 broker 联调编排与 CI 容器化（RabbitMQ / NATS JetStream / Kafka TLS+SASL + 根仓 `mq-integration` job）

- 时间：2026-12-31
- 范围：根仓 `scripts/mq_it_ci.sh`（新增）、`.github/workflows/ci.yml`、`README.md`、`deploy/README.md`、`CHANGELOG.md`、`TESTING.md`、`docs/optimization/message-queue-roadmap-2026-12-25.md`、`stepby-axum/docs/testing-guide.md`（b690 附录）+ 本报告与主台账 §99。
- 前置：b689（三仓基线 root `bc4e973` / stepby-axum `b482e4e` / stepby-vue `6e70799a`；Kafka TLS/SASL 与真实多协议 broker 联调已闭环，M4 剩余边界为 CI 容器化）。
- 结论：**M4 的三 broker 真实联调已固化为仓库内唯一共用脚本并接入根仓 CI 阻断链**——`scripts/mq_it_ci.sh`（`run|up|test|down`）使用真实 Docker 容器拉起 RabbitMQ 3-alpine、NATS 2-alpine JetStream、Apache Kafka 3.9.0 KRaft 五监听器（PLAINTEXT/SSL mTLS/SASL_PLAINTEXT/SASL_SSL），生成自签 CA/服务端/客户端/错 CA 材料与 PKCS12 keystore、预置 PLAIN 与 SCRAM-SHA-256/512 用户，执行 8 组真实 outbox→broker→consumer 集成测试（5 正向 / 3 负向）；根仓 `.github/workflows/ci.yml` 新增 `mq-integration` job（13 job，`release-gate.needs` 11 项阻断），并同步修正部署文档中残留的 12 job/14 处 checkout/10 阻断项旧口径。本机 Docker 以最终脚本执行 `bash scripts/mq_it_ci.sh run` **8/8 场景 PASS / EXIT=0**，退出后容器与卷零残留；三把 CI 静态守卫（checkout/gate-coverage/lockfile）selftest+本体与 PyYAML 校验全部通过。

## 1. 方案核查与比选

| 议题 | 候选方案 | 取舍与落地 |
| --- | --- | --- |
| 远端 CI 实跑 vs 仓库内可验证落地 | A. 等待根仓 remote 配置后触发真实 GitHub Actions；B. 先在仓库内完成 CI 容器化并用同一脚本在本机真实 Docker 等价验证；C. 只补 YAML 配置单测/mock 测试 | **选 B（保留 A 为外部剩余项）**：根仓 `git remote -v` 为空，远端实跑无法触发；C 会制造“配置绿但从未跑过真实 broker”的假绿。B 把三 broker 编排写成 CI 与本机共用脚本，本机真实容器全流程可证伪，推送后远端 job 只需调用同一命令。 |
| CI 编排形态 | A. 每个 broker 独立 matrix job；B. 单个 `mq-integration` job + 单脚本内部顺序执行 8 场景 | **选 B**：三个外部驱动共享同一份 `stepby-axum` 编译产物与 `frontend-dist` artifact，拆三个 job 会重复 checkout/编译（首次全特性编译耗时高、且三个 job 争用 runner）；单 job 内场景隔离只靠环境变量切换，出错能顺序定位。timeout 60 分钟覆盖首次编译。 |
| 真实 broker 来源 | A. 使用外部云托管 broker；B. Docker 官方镜像 `rabbitmq:3-alpine` / `nats:2-alpine` / `apache/kafka:3.9.0`；C. 嵌入式/模拟 broker | **选 B**：真实协议栈（amqps/confirm、JetStream dedup、Kafka 多监听器 KRaft TLS/SASL）不能由 mock 代替；官方镜像无外部账号依赖，GitHub hosted runner 自带 Docker daemon，镜像版本固定可复现。 |
| 配置与证书生成 | A. 把证书/配置作为夹具进仓；B. 脚本运行时用 openssl 生成全部临时材料；C. 在 Kafka 容器内用 keytool 运行时生成 | **选 B**：临时测试材料不进仓、每次运行重新生成；但 PKCS12 信任库初版被 Java PKIX 视为证书袋而非 trustedCertEntry 导致 mTLS 失败，改为 `ssl.truststore.type=PEM` 直接读 `ca.crt`（keystore 仍用 PKCS12，容器启动正常）。 |
| 跨平台兼容 | A. 只写 Linux 专用命令；B. Git Bash（Windows）与 ubuntu-latest 共用；C. Windows 单独 PowerShell 脚本 | **选 B**：仅对 `docker()` 调用关闭 MSYS 路径转换，`host_path()` 对 MSYS 用 `cygpath -m`；openssl `-subj` 在 MSYS 用 `//CN=...`；容器内路径统一 POSIX。Linux 下自签材料 `chmod 644` 适配镜像非 root `appuser`（owner uid 不同），避免 bind mount 0600 私钥 EACCES。 |

## 2. 落地内容

- **`scripts/mq_it_ci.sh`（新增，根仓，386 行 LF）**：
  - 子命令 `run`（`up` + `test` + `EXIT` trap 清理；失败时 `MQ_IT_KEEP=1` 可保留容器/目录排障）、`up`（只拉起并等待就绪）、`test`（复用已就绪容器跑测试）、`down`（强制清理容器与卷）；依赖 `docker`、`openssl`、`curl`、`cargo` 及 `mq-kafka` 的 C 构建依赖。
  - 默认端口避开本机生产容器：RabbitMQ `127.0.0.1:5673`、NATS `127.0.0.1:4223`（监控 `8223`）、Kafka base `19090`（+1 CONTROLLER 仅容器内 `127.0.0.1:19091` 不对外映射、+2 PLAINTEXT 19092、+3 SSL mTLS 19093、+4 SASL_PLAINTEXT 19094、+5 SASL_SSL 19095）；全部可用 `MQ_IT_*` 覆盖（`MQ_IT_RABBITMQ_PORT`/`MQ_IT_NATS_PORT`/`MQ_IT_NATS_MONITOR_PORT`/`MQ_IT_KAFKA_BASE_PORT`/`MQ_IT_WORK_DIR`/`MQ_IT_CONTAINER_PREFIX`/`MQ_IT_*_IMAGE`）。默认镜像 `rabbitmq:3-alpine`、`nats:2-alpine`、`apache/kafka:3.9.0`。
  - `gen_certs`：自签 CA、服务端（SAN=`DNS:localhost,IP:127.0.0.1`、EKU=serverAuth）、客户端（EKU=clientAuth）、另一不受信 CA（`wrong-ca`）与 `server.p12`（PKCS12，`ssl.keystore.type=PKCS12`）；`openssl_cmd` 捕获 stderr 到 `$WORK/openssl.err`；生成后 `chmod 644 *.key *.crt *.p12`（仅测试材料）。
  - `write_kafka_conf`：生成五监听器 KRaft `server.properties`（`advertised.listeners` 全部 `127.0.0.1`、`controller.listener.names=CONTROLLER`、`ssl.client.auth=required`、`ssl.truststore.type=PEM` 指向 `ca.crt`、`sasl.enabled.mechanisms=PLAIN,SCRAM-SHA-256,SCRAM-SHA-512`、PLAIN JAAS 用户、SCRAM JAAS 模块）与 `start-kafka.sh`（`kafka-storage.sh random-uuid` + `format --add-scram` 预置 SCRAM-SHA-256/512 用户 + `--ignore-formatted` + `kafka-server-start.sh`）。
  - 健康等待：RabbitMQ `rabbitmq-diagnostics -q ping` 90s、NATS `curl /healthz` 60s、Kafka 轮询 `docker logs | grep "Kafka Server started"` 120s（`grep -q` 在 pipefail 下会让 `docker logs` 收到 SIGPIPE 141 误判，故不用）。
  - `run_tests`：校验 `frontend-dist/index.html` 与证书存在后顺序跑 8 组（每组独立 `unset_kafka_env` 防环境变量串扰）：① `mq_driver_it_` 过滤 + `--skip` 负向（RabbitMQ + Kafka PLAINTEXT + NATS）② SSL mTLS ③ SASL_PLAINTEXT PLAIN ④ SASL_PLAINTEXT SCRAM-SHA-256 ⑤ SASL_SSL SCRAM-SHA-512 + mTLS ⑥ 负向 `wrong_password` ⑦ 负向 `wrong_ca`（保留 client cert/key 证明失败在 CA）⑧ 负向 `missing_client_cert`；均带 `--locked --features mq-rabbitmq,mq-kafka,mq-nats --lib`，仅测试临时凭据。
- **`.github/workflows/ci.yml`**：顶部注释 `Jobs（12）→ Jobs（13）` 并新增 `mq-integration` 说明行；在 `cold-start` 后、`release-gate` 前新增 `mq-integration`（`name: MQ integration (RabbitMQ / NATS / Kafka TLS+SASL)`、`needs: [prepare, frontend-dist]`、`runs-on: ubuntu-latest`、`timeout-minutes: 60`）：checkout root / pinned `stepby-axum` / pinned `stepby-vue`、下载 `frontend-dist` artifact 到 `stepby-axum/frontend-dist` 并 `test -f stepby-axum/frontend-dist/index.html`、`apt-get install build-essential cmake libssl-dev libsasl2-dev pkg-config autoconf automake libtool`、`dtolnay/rust-toolchain@stable`、`Swatinem/rust-cache@v2`（`workspaces: stepby-axum`, `key: mq-integration`）、`cargo fetch --locked`、`bash scripts/mq_it_ci.sh run`；`release-gate.needs` 增 `mq-integration`（现 11 个阻断 job）。
- **文档同步**：`README.md`（工程化/CI 与 CI 章节：13 job + 本地复现命令）；`deploy/README.md`（Kafka 构建前置补 Linux 依赖清单、M4 状态更新为 b685/b689/b690、发布级 CI 门禁段 12→13 job、14→16 处子仓 checkout、新增 `mq-integration` 说明、阻断 job 10→11、本地复现命令更新）；`docs/optimization/message-queue-roadmap-2026-12-25.md`（E1/R1 行与 4.1/4.2 综合排序更新：M4 CI 容器化脚本+job 已完成、剩余仅根仓 remote/runner 远端实跑）；`CHANGELOG.md`、`TESTING.md` 新增 b690 条目；`stepby-axum/docs/testing-guide.md` 末尾新增 b690 附录（脚本用法/CI job/端口/场景/排障/Windows 本机复现前置）。无业务产品代码、无配置项、无路由/权限/表/迁移/依赖改动，`stepby-vue` 零改动。

## 3. 真实环境与验证过程

- **脚本与 CI 静态验证（`_logs/b690_guards.log`）**：PyYAML 解析 `.github/workflows/ci.yml`：**13 jobs / mq-integration 10 steps / release-gate needs 11**；`scripts/ci_checkout_guard.py --selftest` 与本体 PASS（所有 job 子仓引用有显式 checkout、六把零容忍门禁已接线、release contract 成立）；`scripts/ci_gate_coverage_guard.py --selftest`（22 条双向）与本体 PASS（GATES 脚本 128 + 命令 6，豁免 15）；`scripts/ci_lockfile_guard.py --selftest` 与本体 PASS（9 条受管 cargo 命令锁定）。
- **本机真实容器全流程（最终脚本字节）**：Docker Desktop（Windows Git Bash + VS Developer PowerShell 环境）执行 `bash scripts/mq_it_ci.sh run` → **EXIT=0，8/8 场景 PASS**（`_logs/b690_mq_run2.log`）：
  - 三 broker 由 `up` 拉起并轮询就绪（`mq_it_ci: 三个真实 broker 已就绪`）；① RabbitMQ + Kafka PLAINTEXT + NATS JetStream **3 passed / 0 failed（4.35s）**；② Kafka SSL mTLS **1 passed（0.86s）**；③ SASL_PLAINTEXT PLAIN **1 passed（0.67s）**；④ SASL_PLAINTEXT SCRAM-SHA-256 **1 passed（0.95s）**；⑤ SASL_SSL SCRAM-SHA-512 + mTLS **1 passed（1.04s）**；⑥ 负向错口令 **1 passed（5.18s）**；⑦ 负向错 CA **1 passed（5.17s）**；⑧ 负向缺客户端证书 **1 passed（5.14s）**。
  - 退出后清理核验：`docker ps -a --filter name=stepby-mq-it` 与 `docker volume ls --filter name=stepby-mq-it` 均为空；生产容器与本机其他项目容器未被触碰。
- **排障过程（均定位并修正于脚本/调用环境，不是产品缺陷）**：
  1. 首次后台执行 `mq_it_ci.sh test` 编译通过但链接失败：从普通 Git Bash 启动时 `/usr/bin` 排在 MSVC 之前，rustc 调用到 Git 自带 GNU `link.exe` 报 `missing operand`。改为从 VS Developer PowerShell 加载 MSVC 环境后在 bash 内把 MSVC `bin\HostX64\x64` 前置到 `PATH`（`cl`/`link.exe` 命中 VS 工具链），并在 `testing-guide.md` 写明 Windows 本机复现前置；CI ubuntu-latest 使用 gcc 无此问题。
  2. 首次 `test` SSL mTLS 场景失败（`dispatch_once` published=0, retried=1）：`docker logs stepby-mq-it-kafka` 显示 broker 校验客户端证书时报 `java.security.InvalidAlgorithmParameterException: the trustAnchors parameter must be non-empty`。定位为 `openssl pkcs12 -export -nokeys` 生成的 truststore 未被 Java PKIX 识别为 trustedCertEntry；改 Kafka 配置 `ssl.truststore.type=PEM` + `ssl.truststore.location=/etc/kafka/certs/ca.crt` 并删除无用 truststore.p12 生成。
  3. 首次 `run` 卡在 `gen_certs`：`bash -x` 追踪显示未加引号的 heredoc（`write_kafka_conf` 的 `<<EOF` 正文）中注释反引号被 shell 当作命令替换执行，`openssl pkcs12 -export -nokeys` 无参数等待 stdin；去掉注释反引号后 `up` 秒级就绪。
  4. 更早会话已修正并保留：openssl `-subj` 在 Git Bash 的 MSYS 路径改写（`subject_arg` 双斜杠）、仅对 docker 包装 `MSYS_NO_PATHCONV=1` + `host_path` 用 `cygpath -m`、Kafka `CONTROLLER` 监听从 `0.0.0.0` 改 `127.0.0.1`（Kafka 拒绝 nonroutable meta-address）、`wait_kafka` 不用 `grep -q` 防 pipefail SIGPIPE、Linux 容器非 root 读取自签材料权限 `chmod 644`（为 CI runner 预备）。
- **验证边界**：本机 Docker 运行证实脚本全流程与真实 broker 协议联调；Linux GitHub hosted runner 的首次全特性依赖编译与 `mq-integration` 实际执行仍受根仓无 remote 阻塞（未伪造通过）。

## 4. 同类横向检索（四维）

1. **同判据（CI job 计数/阻断清单/checkout 契约/脚本命令规则）**：全仓检索 `12 job|Jobs（12）|10 个阻断|14 处子仓 checkout`，发现活文档 `deploy/README.md` 发布级 CI 门禁段仍写「12 个 job / 14 处子仓 checkout / 阻断 job 10」——与 `.github/workflows/ci.yml` 实际 13 job / 16 处子仓 checkout / release-gate needs 11 冲突，已一并更新为 13 job、列出 `mq-integration`、16 处 pin、阻断 11、`frontend-dist` 消费清单加 `mq-integration`；`CHANGELOG.md` 的 b669 旧条目与 `docs/optimization/admin-console-audit-2026-12-18-b669.md` / 主台账 §78 是历史快照（记录当时状态，非现行契约），不改写历史；`README.md` 两处简介此前已改 13 job 并复核一致。三把 CI 守卫扫描全 workflow：新增 job 通过 checkout 守卫 L1/L5/L7-L10、gate-coverage 覆盖（GATES 128+6 全有载体）、lockfile 守卫（9 条受管 cargo 命令均 `--locked`）。
2. **同入口（脚本/环境变量/测试过滤与驱动入口）**：CI `mq-integration` 与本机 `run` 调用同一 `scripts/mq_it_ci.sh run`，不存在第二份 broker 启动逻辑；脚本 `test` 与 8 组场景调用同一 `cargo test --locked --features mq-rabbitmq,mq-kafka,mq-nats --lib` 入口，环境变量名（`MQ_IT_RABBITMQ_URL`/`MQ_IT_NATS_URL`/`MQ_IT_KAFKA_*`/`MQ_IT_KAFKA_NEGATIVE_MODE`）与 `src/service/mq_drivers.rs` 既有集成测试读取口径一致（b685/b689 已落地），脚本仅设值不改测试代码；`prepare` 输出 pin 被新 job 的 axum/vue checkout 与 `frontend-dist` 下载消费，和 backend/cold-start 同构。
3. **同渲染分支（活文档/job 列表与脚本注释）**：根 `README.md`（23、327 行）、`deploy/README.md`（CI 门禁段）、`.github/workflows/ci.yml` 顶部 Jobs 注释、`docs/optimization/message-queue-roadmap-2026-12-25.md`（E1/R1/4.1/4.2）统一为 13 job；`stepby-axum/docs/testing-guide.md` b690 附录记录脚本用法/端口/场景/Windows 前置；`deploy/README.md` M4 段修正了 b685 遗留的「Kafka TLS/SASL 未启用」过时表述。
4. **共享工具/全部调用方**：`scripts/mq_it_ci.sh` 为新增唯一编排入口（CI + 本地共用）；`scripts/ci_*` 守卫未改代码，仅新增 job 后重新跑 selftest+本体全 PASS；脚本内 `docker()` 包装仅影响本脚本调用（不改宿主全局 env），`host_path()` 兼容 `cygpath`/原样路径（Linux 直通），`cleanup` 在 `run` 退出 trap 与 `down` 子命令两处共用；对全仓 `*.sh` 做反引号扫描（57 处多为注释），确认未引用 heredoc 的命令替换问题仅本脚本一处并已去除；`chmod` 仅作用于临时工作目录 `$WORK/certs` 内测试自签材料，不触碰仓库/生产证书。未改任何共享业务函数/依赖/配置文件，无其他调用方受影响。

## 5. 验证与收尾

- 真实容器 `run` 8/8 PASS 与清理零残留见 §3 及 `_logs/b690_mq_run2.log`；CI 静态验证见 `_logs/b690_guards.log`。
- 文档同步：本报告、主台账 §99、`README.md`、`deploy/README.md`、`CHANGELOG.md`、`TESTING.md`、`docs/optimization/message-queue-roadmap-2026-12-25.md`、`stepby-axum/docs/testing-guide.md`；`stepby-vue` 零改动。
- 收尾：`git diff --check`、脚本 EOL（LF）检查、`doc_num_guard.py`、`run-gates.py --only doc` 提交前跑、`dangling_audit.py` 提交前后、三仓提交与 gitlink 核验记录见主台账 §99 收尾段与 `_logs/b690_*` 日志。
- 提交：`stepby-axum` 文档提交 `e7a7c03`（`docs(b690): add M4 real broker integration and CI containerization guide`，仅 `docs/testing-guide.md` 追加附录 9 行）；根仓主提交 `4760906`（`ci(b690): add real MQ broker integration script and mq-integration CI job`，含 `scripts/mq_it_ci.sh`、`ci.yml`、全部文档同步与 `stepby-axum` gitlink → `e7a7c03`）；`stepby-vue` 无改动；随后仅做报告/主台账的提交哈希回填文档提交。

## 6. 未覆盖边界与剩余项（按推荐顺序）

1. E1 远端 CI 实跑（根仓无 remote；b690 已完成 `mq-integration` 脚本+job 与本地真容器 8/8，剩余为推送根仓并触发 GitHub Actions runner 首轮实跑，验证 Linux 首次全特性编译耗时与 artifact 消费）。
2. E2 真实外部账号/平台凭据/试点用户验收（P1，业务方前置，禁止 mock/夹具冒充外部验收）。
3. E3 多主机跨网络 Redis Cluster/Sentinel 拓扑（P2，需应用集群连接模型或外部代理；云托管 CA 差异与握手失败细粒度诊断）。
4. R3 ABAC/OPA、R4 云 KMS SDK、R5 高级 BPMN/BI（P3，需产品/外部凭据立项）；R6 NL2SQL 暂缓。
5. Kafka 侧未覆盖边界（继承 b689）：加密私钥真实握手、Kerberos/GSSAPI、OAuthBearer、远端托管 Kafka CA 差异；不属本轮范围。默认只跑本会话定向测试，未跑全量（按十轮节奏留待下一全量轮）。
