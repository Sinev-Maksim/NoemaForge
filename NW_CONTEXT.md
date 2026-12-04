# NW_CONTEXT — Night Watch × NoemaForge

> **Назначение:** накопительный, проверяемый контекст части NoemaForge, связанной с Night Watch (NW), его автономным циклом разработки (NWEV), интеграцией с NF и текущими ограничениями. Читать перед продолжением работ по NW.  
> **Последняя содержательная сверка:** 2026-12-04. **Статус документа:** working context / не release-evidence и не замена канонических NF-политик.  
> **Область:** NoemaForge / Night Watch. **Видимость:** репозиторий GitHub публичный; не помещать в этот документ приватные логи, секреты, персональные данные, содержимое локальных закрытых каталогов и непроверенные утверждения.
>
> Этот файл создан по прямому требованию владельца проекта: **после обработки каждого пользовательского запроса проверять, требуется ли обновить контекст Night Watch**. Если есть значимое изменение, обновлять файл с датой, основанием и оценкой достоверности. Если изменений нет — не делать пустой commit. В отсутствие доступа к GitHub подготовить patch/полный текст и явно обозначить, что репозиторий ещё не обновлён. Новые утверждения не должны превращать PENDING/BLOCKED в PASS без новых evidence.

## 0. Межчатовый протокол проекта «ОС_ИИ» (обязательный)

**Требование владельца, 2026-11-23:** этот документ — **хранитель контекста Night Watch между всеми чатами ChatGPT Project «ОС_ИИ»**, а не только README или журнал GitHub. Его надо использовать для восстановления рабочего состояния при переходе между чатами, после длинных диалогов или потери части истории.

### 0.1 Две поверхности и единый источник истины

- **Основная версия (authoritative):** корневой `NW_CONTEXT.md` в репозитории `Sinev-Maksim/NoemaForge`. До принятия [draft PR #355](https://github.com/Sinev-Maksim/NoemaForge/pull/355) она живёт в ветке `codex/task-nw-context-20261123`:
  `https://github.com/Sinev-Maksim/NoemaForge/blob/codex/task-nw-context-20261123/NW_CONTEXT.md`.
  После merge источником становится **только явно согласованная принимающая ветка/новая maintenance-ветка**, а не угадываемый `main`.
- **Project «ОС_ИИ»:** файл **обнаружен среди Project sources/files при проверке 2026-11-23**. Перед тестовыми GitHub-записями он совпадал с GitHub-версией по содержанию, за исключением завершающего LF. После GitHub-обновлений этот снимок **устарел** и его нужно обновить отдельно. Он остаётся fallback при недоступности GitHub. Загруженный файл **не синхронизируется автоматически** с GitHub. Факт его присутствия/актуальности необходимо проверять отдельно. Если Project-снимок и GitHub расходятся, сообщить о drift, прочитать новый GitHub SHA и использовать доказанный более свежий источник; не объединять конфликтующие изменения молча.
- **Project Instructions:** чтобы правило действовало в *новых чатах*, его текст должен быть добавлен пользователем в настройки самого ChatGPT Project. Одного `AGENTS.md` из GitHub недостаточно: он действует для репозиторных агентов, но не устанавливает Project Instructions в интерфейсе ChatGPT.
- **Project memory и история чатов:** вспомогательные источники для восстановления деталей, не заменяют проверяемых HEAD/checkpoint/gates. Нельзя обещать автоматическую фоновую синхронизацию или выполнение при отсутствии доступа к репозиторию.

### 0.2 На старте каждого нового чата проекта

1. Если запрос касается Night Watch, NWEV, self-heal, Dev Team, NW-Git/Claude/Codex, интеграции NF, сначала открыть **последнюю подтверждённую** версию `NW_CONTEXT.md` через GitHub connector/доступный источник. Если доступ невозможен, читать Project-снимок, явно отметить его provenance и возможную устарелость. Если нет ни того ни другого, не восстанавливать точные значения из догадок.
2. Прочитать разделы §1 «Краткий текущий статус», §7 «Текущие задачи», §8 «Как продолжать», §10 «Правило обслуживания» и **последние записи журнала**. По требованию задачи развернуть остальные разделы, ссылки/исходники и Project-чаты.
3. Держать различными `VERIFIED_OPERATOR_OUTPUT`, `VERIFIED_OFFLINE_ARTIFACT`, `SOURCE_PRESENT`, `DOCUMENTED_POLICY`, `PROPOSED`, `BLOCKED/UNKNOWN`. При противоречии не подменять значение более удобной версией; запросить/собрать независимые доказательства.
4. Начать с текущего незавершённого шага. Не запускать повторно уже завершённый `prepare` и не повторять 9/9, не менять dirty main checkout, не снимать `RELEASE_BLOCKED` или model-call gates.

### 0.3 После обработки каждого пользовательского запроса в «ОС_ИИ»

1. **Проверить затронут ли Night Watch**: появилось ли подтверждённое решение, новый run/SHA, результат команды, тест, review/CI, статус gate, новая спецификация, blocker, изменённый план или next action.
2. Если изменился — **обновить этот же файл**: верхний статус, необходимый тематический раздел, §10 журнал с датой и типом evidence. Обновление осуществлять на отдельной разрешённой ветке и через PR. Нет изменения — нет пустого коммита.
3. Перед записью перечитать последнюю версию (blob SHA) и проверить отсутствие конкурирующего обновления. При конфликте — diff/rebase содержимого, не перезаписывать вслепую.
4. После записи выполнить read-back и сообщить пользователю **фактический GitHub commit/ref/PR**. Если запись недоступна — дать полный актуализированный файл или patch, написать `NOT_PERSISTED` и не заявлять об успехе. Восстановить синхронизацию Project-снимка отдельно; **не говорить, что Project-файл автоматически обновился**.
5. Запреты на секреты, автоматические model calls, approve/merge/release и target evidence действуют независимо от необходимости обновить контекст.

### 0.4 Рекомендуемая Project Instruction (копировать в настройки проекта «ОС_ИИ»)

> Для всех чатов проекта «ОС_ИИ»: `NW_CONTEXT.md` — межчатовый хранитель контекста Night Watch/NWEV. Перед работой по Night Watch сначала найди и прочитай актуальную GitHub-версию `Sinev-Maksim/NoemaForge` → `NW_CONTEXT.md` (до merge PR #355: ветка `codex/task-nw-context-20261123`); при недоступности используй прикреплённую к Project копию, отмечая её дату и возможную устарелость. После каждого запроса проверяй, изменился ли NW-контекст. Если изменился, обновляй тот же файл с точными SHA/run/evidence на отдельной ветке/PR; после записи проверяй read-back. Если доступ к записи отсутствует, выдавай patch и честно отмечай `NOT_PERSISTED`. Не повторяй завершённые циклы, не обходи review, ToolProxy, epoch, sandbox и release gates; `BLOCKED` не превращай в PASS без доказательств. Для нерелевантных запросов не делай пустых commits.

## 1. Краткий текущий статус (2026-12-04)

| Слой | Состояние и evidence |
|---|---|
| Основной NF checkout пользователя | Dirty, не трогать; на Windows существует отдельная клонированная лабораторная копия. |
| База лаборатории NF | `release/0.33.0-dev` @ `ab12cb61959066fe3f5b7ad12360e497441fabd1`. Это **approved exact SHA только для EXTERNAL_OPERATOR_LAB**, не production integration approval. |
| Родительский цикл NWEVX | `NWEVX-20261115T145907-9bcd6f2eb0`; стадия `NINE_COMPLETED_CHECKPOINTED`, DEV-003…011 = 9 принятых advisory-итераций; 32/32 модельных вызова. |
| Родительский checkpoint | Git HEAD `5306d41a92f7c35ba38def068ab4ce8e70efa6a2`; checkpoint SHA256 `c42c2fc2bb985a5f7015881f04db6e617220bc07f4116a7b927ae0ac7cebd756`. |
| Подготовленный NWEV v2.1 run | `NWEV21-20261123T130839Z-2100f6c96`, `PREPARED_INTEGRATION_BLOCKED`; native Git ancestry сохранена, workspace CLEAN, freeze verified: **574 файла тестов по SHA**, а **не 574 выполненных теста**. |
| Разрешение модельных вызовов в NWEV21 | `model_calls_authorized=0`. Новые Claude/Codex-вызовы не разрешены этим preflight. |
| Реальный NF-native runtime | `native_runtime_connected=false`. **2026-12-02 USER_REPORTED:** Debian-host сейчас недоступен из-за деградирующего диска; никакого чтения, запуска или установки на нём ради NW до решения вопроса сохранности данных. ToolProxy/epoch/lease/review/sandbox не подтверждены. |
| Release и публикация | `release=BLOCKED`, `publication=false`. Debian target acceptance = `BLOCKED_TARGET_UNAVAILABLE`. |
| INFRA-01 offline contract probe (operator output 2026-11-30) | `ok=true`, `no_writes=true`, parent pin verified; 574 frozen test **files** verified. Router sealed reference returned `LOCAL_REVIEW_CODE_BLOCK` with `review_gate_pass=false`, CodeRabbit required, missing providers. Preview schema subset only; no native events emitted. |
| Текущая ближайшая задача | **2026-12-04 VERIFIED_OPERATOR_OUTPUT:** owner exact-SHA Windows `AF_PIPE` transport smoke at `d5d36b7348e59b701e7bb37d317dcded28fc0afb` **PASS**, `native_ipc_roundtrip_observed=true`, failures=[], Windows 8/8 targeted tests PASS; transport mechanics verified on user host, NOT ACL/privileged NF gate. **OWNER_DECISION:** stop step-by-step manual loop; use bounded external Claude implementer → deterministic Windows tests → independent Codex review and source-linked codebase map. GitHub issue #360, stacked draft PR #361 (`nw/windows-native-agent-lane-20261204` based on draft PR #357) created. Code map (6 zones), full tracked-source inventory script, 5 tests, opt-in single-command PowerShell agent launcher. GitHub Windows runner job `145039651902` 13/13 tests PASS + launcher AST PASS at head `8bcbadb...`; general Ubuntu Quality gate FAILED on unrelated Admin GUI route-inventory mismatch `/api/aat/run-all-pipelines` (not silently cleared). Current staging HEAD `fcfb85e313fc0ca8d0963279e1118e691a612484`: Windows job `145041524775` 13/13 tests and PowerShell AST PASS, UAT `145041525221` PASS; overall Premerge run `47333104691` **FAIL** due unrelated Ubuntu Admin GUI route-inventory mismatch `/api/aat/run-all-pipelines` (job `145041895526`), tracked in GitHub issue #362. No claim of full CI success. **Claude/Codex user-host CLI calls NOT EXECUTED by assistant**; script requires explicit user -Run and authentication. NF native model calls=0, A3–A7 BLOCKED, no merge/release. WSL2 SUPERSEDED. **2026-12-04 USER_OPERATOR_BLOCKER:** Windows fetch of staging branch succeeded but assistant-supplied `$sha` had 2 extra trailing hex chars (`...6124841a` instead of exact current PR #361 HEAD `fcfb85e313fc0ca8d0963279e1118e691a612484`); scripted `SHA_MISMATCH` stopped **before checkout and before external Claude/Codex calls**. Fix is correct 40-char SHA and compare with already fetched `FETCH_HEAD`, no re-fetch required. PR #361 head verified live, `native_nf_model_calls_authorized=0`, release BLOCKED. **2026-12-04 USER OPERATOR BLOCKER RESOLVED IN SOURCE:** checkout at exact SHA `fcfb85e313fc0ca8d0963279e1118e691a612484` succeeded, then `Invoke-NW-Windows-AgentLane.ps1 -Run` stopped on `codex login status` with `Logged in using ChatGPT` as `NativeCommandError` (Windows PowerShell 5.1 `$ErrorActionPreference=Stop` + stderr redirection), **before agent worktree creation and before Claude/Codex model invocations**. New staging PR #361 HEAD `7ec2d0bc1c012df98860b1b7003f150d07a81c38` handles all Claude/Codex/test native stderr by scoped Continue + exact exit code, includes PS5.1 positive/negative exit self-test, and now confirms Windows CI job `145052247309` SUCCESS (PS AST, PS5.1 stderr test, offline dry-run, native tests). **Full exact-head CI completed FAIL overall**: Premerge push run `47336247932`, Windows job `145052247309` SUCCESS, UAT job `145052248022` SUCCESS, Ubuntu quality job `145052595753` FAILURE for the *same* unrelated Admin GUI route-inventory assertion `/api/aat/run-all-pipelines` (#362). Not waived or counted as PASS. Re-fetch exact new SHA and run once; no runtime/toolproxy/epoch/lease/security gate promotion. **2026-12-04 USER_OPERATOR_RUN:** Source `7ec2d0bc1c012df98860b1b7003f150d07a81c38` checked out successfully; `-Run` created separate branch/worktree `nw-agent/windows-20261204T124314`, then `CLAUDE_IMPLEMENTATION_ROUND=1` terminated with `CLAUDE_FAILED_ROUND_1`. Claude CLI process attempted exactly once, actual provider request/charge UNKNOWN, no Codex reviewer call evidenced; worktree/evidence directory MUST BE PRESERVED and inspected before retry. **SOURCE_PRESENT recovery:** stacked draft PR #361 branch now adds read-only `Inspect-NW-Windows-AgentRun.ps1` that locally classifies private `claude-1.json` without disclosing raw prompts/tokens, checks CLI version/help flags and worktree dirty state; launcher preflights required CLI flags and prints safe diagnosis on future failures. No model calls by assistant. Existing NF model_calls_authorized=0, A3–A7 BLOCKED and release BLOCKED. **2026-12-04 CURRENT QA:** code staging PR #361 exact HEAD `8284cb6bbc9f7320eed7a4ed0b92ea225b1c0ec4`, Windows CI job `145056057062` SUCCESS (native tests, PS5.1, private-safe synthetic Claude error classification, dry-run); overall Premerge run `47337365150` FAIL due unrelated Admin GUI issue #362. Require owner private-safe inspector on saved run `20261204T124314` before any retry; no new model calls by assistant. |

**Не путать три типа успеха:** (1) пакет прошёл offline self-test; (2) лабораторная итерация получила advisory review; (3) код прошёл NF-native gates и target acceptance. Ни (1), ни (2) не означают (3).

## 2. Назначение и границы системы

**NoemaForge (NF)** — local-first, privacy-first AI OS. Night Watch — существующий контур работы с кодом, независимым review, управлением ошибками и evidence. NWEV — дополнительный лабораторный цикл развития NW/NF, который должен **переиспользовать**, а не дублировать, NF-native механизмы.

Ответственности различаются:

- **NF architecture/control plane:** `AGENTS.md`, `noemaforge/docs/reference/PROJECT_CONTEXT.md`, `noemaforge/docs/architecture/ARCHITECTURE.md`, ToolProxy, Contract Epochs, Resource Lease, Dev Team, Worktree Manager, Code Evolution, Evolution contracts, Code QA.
- **Native Night Watch:** самостоятельный Windows self-heal harness, provider routing и транспорт, recovery, patch proposal, immutable regression, independent review routing, history continuity.
- **NWEV laboratory orchestration:** девятиитерационные окна, бухгалтерия вызовов/попыток, checkpoint, provenance, scratch Git history, bounded interruption/replay; не подменяет authority NF.
- **Owner/operator:** выбирает точный Git SHA и режим, разрешает новые модельные вызовы и опасные действия отдельно. Архитектурный review и release — отдельные решения.

Для NF-native действий запрещён обход ToolProxy/capability-token/Contract Epoch. Внешний лабораторный режим допускается только при явной метке `EXTERNAL_OPERATOR_LAB` и не вправе называться native, production-ready или release-approved.

## 3. Неизменяемые правила и критерии качества

1. **План существует с первого шага.** Девять — число **различных принятых DEV-итераций** между накопительными ревизиями, не лимит модельных вызовов и не девять уровней root-cause extrapolation NW.
2. После каждых 9 принятых итераций: summary, точные SHA и evidence, architecture delta, regression и отрицательные тесты, независимый review, невыполненные риски, следующая очередь до 9, новый run/authorization. Старые шаги автоматически не повторяются.
3. Считать отдельно: `development_iterations_accepted`, `model_calls` / reservations, `product_attempts`, `control_plane_retries` и `review_calls`. Ошибка транспорта/провайдера не равна PRODUCT repair attempt.
4. `SUCCESS_FIRST_MAX_EVIDENCE`: сохранять доказательства и продолжать независимые безопасные задачи, если отдельная задача заблокирована; не обходить hard-stop, бюджет, reviewer и release gate.
5. Exact candidate SHA, от какого HEAD получен diff, зафиксированные тесты, trust provenance и reviewer identity — обязательны. Старый review не переносится на новый SHA.
6. В Native Night Watch regression-тесты self-heal защищены от изменения самим циклом исправления. Новые тесты добавляются отдельно и проверяются; тесты, изменённые при операторской разработке, нельзя автоматически приписывать self-heal.
7. Любой unknown/incomplete evidence => BLOCKED/PENDING, а не предполагаемый PASS. Локальный Codex PASS — **advisory**, если нет полного NF-native review gate.
8. Никаких `reset` / `clean` / `stash` в dirty main checkout, скрытого `push` / `merge` / `release` / переключения epoch. Lab-run и истории прежних циклов должны оставаться нетронутыми.
9. Один активный тяжёлый/model worker, если явно утверждённая epoch/policy не разрешает иначе; тяжелые runtime-действия требуют operator approval и ресурса/lease.
10. Тесты, написанные/изменённые моделью, нельзя запускать как произвольный Python под учётной записью пользователя с секретами: требуется непривилегированная песочница, минимум прав, ограничение egress.
11. Архитектурные источники проверять по **фактически выбранному Git SHA**, не по названию файла из более старого архива. `AGENTS.md` содержит исторические сведения про ветку `release/0.32.2-hardening`; это не подтверждает актуальный integration target.
12. Нельзя утверждать Linux/Debian target acceptance по Windows unit/self-test и нельзя использовать sealed archive как аттестацию активной установленной версии.

## 4. Что уже есть в Native Night Watch

Пользователь предоставил архив `NoemaForge-NightWatch.rar` (проверка 2026-11-17): около 46 005 записей. Содержит каталог `current/`, историю и отдельный исправленный routing-кандидат. Архив не равнозначен запущенному runtime на машине.

- В `CURRENT_RELEASE.json` каталог `current/` обозначен как Night Watch Self-Heal **v3.8.5** с `deployedAt=2026-09-21T10:30:39.7824061Z`, `exactBase=a3c172f5d60113876f0c103010de411fc30b8c38`. Это утверждение **манифеста архива**, не независимое подтверждение deployment в ноябре.
- Хеш-проверка `current/SHA256SUMS.json`: **34/34** доступных файлов совпали. В более позднем sealed-пакете NWEV21 отдельно закреплены 32 reference-файла: это **другой показатель**, не противоречие.
- Исходные routing-тесты `current/payload/`: **21/21 PASS**. Исправленный `corrected/`: **35/35 PASS** в изоляции. `candidate-review-result.json` имеет `HARNESS_ERROR` / `reconstruction=NOT_RUN`: нельзя считать corrected-кандидат внедрённым.
- `HARNESS_REGRESSION_SELFTEST.py`, `PROVIDER_ROLE_DEGRADATION_SELFTEST.py`, `WINDOWS_STARTUP_HARDENING_SELFTEST.py` в архивном офлайн-аудите дали PASS; это не аттестация живого хоста.
- В историческом self-heal log: `IMPLEMENTATION=PASS` при `ACCEPTANCE=PENDING` и недоступном отличном reviewer; не маркировать как полноценный independent PASS.

Реализованные механизмы (переиспользовать):

| Native компонент / контракт | Назначение |
|---|---|
| `RUN_AGENT_SELF_HEAL.ps1` | Существующий bounded self-heal loop и safety state machine; не заменять новым независимым контроллером. |
| `INVOKE_CLAUDE_AGENT.ps1`, `INVOKE_CODEX_AGENT.ps1`, `PROVIDER_ROLE_POLICY.json`, `AGENT_PROTOCOL.json` | Provider capability, availability, CLI transport/failover, роли implementer/reviewer, структурированные результаты. |
| `RUN_LOCAL_ROUTING_CONTRACT_INNER.ps1`, `SELF_HEAL_POLICY.json` | Exact-base Git isolation, попытки/обрывы, repair bounds, degradation, rollback. |
| `NIGHT_WATCH_DEVELOPMENT_RULES.md`, `ENGINEERING_GUARDRAILS.json` | Immutable regression, scope, evidence-first, rollback, запрет обхода hard-stop. |
| `HISTORY_CONTINUITY_POLICY.json`, `MERGE_HANDOFF_HISTORY.py` | Накопительная история и handoff без потери lineage. |
| `BUILD_VALIDATION.json`, `FAILURE_RESOLUTION_MATRIX.json`, `PRE_SEND_DRY_RUN.py` | Типизированная диагностика и pre-send/fault-injection проверки. |

**Источник:** архив пользователя и `NWEV_Native_NightWatch_Audit_2026-11-17.md`. Для актуального поведения установленного NW необходим новый read-only runtime probe.

## 5. Реальные NF-native модули и ограничения

GitHub: `https://github.com/Sinev-Maksim/NoemaForge`. Файлы присутствуют в определённых ветках/коммитах, но **не обязаны присутствовать все в одной рабочей базе**.

| Файл / поверхность | Роль |
|---|---|
| `noemaforge/src/code_evolution_loop.py` | TODO/task → propose → (explicit apply) → tests → (explicit commit) → outcome. |
| `noemaforge/src/dev_team_runtime.py` и `dev_bounded_loop_runtime.py` | Dev Team и bounded checkpoint/stop. `dev-bounded-loop-policy.json` имел `status=shadow`, `forbid_auto_apply=true`, `require_admin_approval=true`. |
| `noemaforge/src/code_qa_runtime.py` | Последовательные review/test-gap sub-team, разнообразие моделей; offline scaffolding по умолчанию. |
| `noemaforge/src/safe_worktree_evolution_runtime.py` и `worktree_manager.py` | Safe worktree policy и Git boundary. |
| `noemaforge/src/evolution_execution_contracts_runtime.py` | Проверка типов `noemaforge.evolution-execution/v1` (см. ниже). |
| `noemaforge/src/toolproxy.py`, `epoch.py` | Capability boundary, привязка токена к immutable Contract Epoch, операторское переключение epoch. |
| `noemaforge/src/night_watch_routing_runtime.py` | Reviewer/provider readiness, independent identity, exact SHA, CodeRabbit gating; найден в GitHub ветке `night-watch`, **отсутствует** в выбранной лабораторной `release/0.33.0-dev`. |
| `noemaforge/src/evolution_adapters/night_watch_readonly.py` | Старый read-only legacy-NW observer; найден в `night-watch`, **отсутствует** в выбранной лабораторной базе. Не умеет автоматически интерпретировать новые NWEVX/NWEV21 события. |

**Девять типов NF Evolution:** `EvolutionRun`, `EvolutionWorkItem`, `EvolutionEvent`, `EvolutionAgentRequest`, `EvolutionAgentResult`, `EvolutionResourceLease`, `EvolutionMutationEvidence`, `EvolutionIndependentReviewEvidence`, `EvolutionReleaseGateResult`. Канонические схемы — `noemaforge/contracts/evolution_*.schema.json`, не JSON, придуманный исполнителем.

Важные требования валидатора: независимый producer/reviewer, точное совпадение `reviewed_head == target_head` и неистёкший review; тяжёлый resource lease exclusive/approved/one-active; manual gate PASS требует `manual_marker` и `operator_approved=true`; `EvolutionRun` требует инвариантов ToolProxy, epoch, one-worker, explicit approval и no-hidden-autostart. Схема может подтверждать **формат**, но не происхождение provider proof: это отдельная trust boundary.

Night Watch router в `night-watch` требует CodeRabbit при scope `code`, `config` и `infra`; для `markdown` — когда затронут prior reviewer CodeRabbit. Ненаблюдаемый provider или отсутствующий live PR review ведёт к BLOCKED/YIELD, не PASS.

## 6. История разработки и доказательства

### До первого полноценного девятиитерационного окна

- Исторический `NWEVQ-20261112T082827-553f7b0` завершился на **9/9 модельных вызовах**, не 9 DEV-задачах. Не переиспользовать его счётчик и не replay уже выполненное.
- DEV-001: candidate `38003924d98f2c3a9989dbdf31d2c2f300279f5e`, локальный advisory review.
- DEV-002: первоначальный candidate `3e345ba82d582fa6eccd97941fe3a5546f8ec03b`; исправленный `47d8b69a9efffb052821c2ce0719c92190e334ea`. **25/25 unit tests PASS** на локальных источниках; независимое подтверждение исправленного SHA и authoritative исходный task spec не установлены.
- Реконструкция старого контракта DEV-002 и trust-boundary cases — материал для дальнейшей работы, не автоматически утверждённая исходная спецификация.

### NWEVX: DEV-003…DEV-011 (завершённый лабораторный этап)

Run `NWEVX-20261115T145907-9bcd6f2eb0`; `NINE_COMPLETED_CHECKPOINTED`; **9/9 distinct DEV iterations, 32/32 model calls**. Итоговый HEAD и checkpoint SHA — в `1.

Реализованные девять вспомогательных модулей и соответствующие тесты:

1. `nwev_call_accounting.py` — учёт вызовов.
2. `nwev_review_outcome_contract.py` — review outcome.
3. `nwev_provenance_payload.py` — provenance.
4. `nwev_trusted_evidence_gate.py` — trust/evidence checks.
5. `nwev_iteration_ledger.py` — ledger итераций.
6. `nwev_architecture_gate.py` — architecture gate.
7. `nwev_batch_checkpoint_gate.py` — checkpoint после окна.
8. `nwev_cycle_replay_policy.py` — replay.
9. `nwev_evidence_rollup.py` — сводка evidence.

Экспорт `NWEV_9of9_Code_Review.zip`: 18 source/test файлов; SHA256 архива `cc9ae3b5cf60d4c0d161eb8f581b26db045f7d1a5fe58b9b839b34279cae97f1`; 139 локальных unit-тестов PASS + 7 дополнительных boundary probes. Они подтверждают модули, **не сквозную интеграцию NF**. Финальный DEV-010 имел `DONE_ADVISORY` после зафиксированных repair failures; финальное состояние сохранять без переписывания истории. Архитектурное approval = PENDING, Debian = BLOCKED.

### Bridge v2 Candidate (не запускать)

`NWEV_ExecutionBridge_v2_Candidate` проходил 16/16 локальных offline tests и mock 9/9, но **отвергнут как NF-native исполнитель**: использовал собственный `git init` вместо настоящей NF ancestry, параллельный review/ledger, прямой CLI Claude/Codex, допускал изменения защищённых тестов, не подключал ToolProxy/epoch/lease/sandbox и не менял настоящие NF touchpoints. **Статус: SUPERSEDED_DESIGN_REFERENCE / NO-GO.** Не вызывать `review_executor.py --cloud-ok` / `nwev_v2.py resume`.

### NWEV v2.1 foundation (последнее подтверждённое пользователем)

Подготовительный пакет `NWEV21_NF_Native_Execution_Pack`: проверка 42 файлов, sealed 32 NW reference-файлов, **12/12 offline fixture tests PASS**. На Windows пользователь успешно выполнил:
- независимый `git clone` от `release/0.33.0-dev` @ `ab12cb61959066fe3f5b7ad12360e497441fabd1`; исходный main checkout не менялся;
- `nwev21.py inspect` → пакеты/родительский checkpoint/9 schemas подтверждены, оба модуля NW в source отсутствуют;
- `nwev21.py prepare` → `NWEV21-20261123T130839Z-2100f6c96`;
- `nwev21.py status` → `PREPARED_INTEGRATION_BLOCKED`, workspace_clean=true, frozen_tests_verified=574, native_runtime_connected=false, model_calls_authorized=0, release=BLOCKED.

**Не выполнять повторно** `clone` или `prepare` в уже созданных каталогах. Лабораторная база одобрена только для prep, а не для live NF-native execution.

## 7. Текущие задачи, блокеры и следующий безопасный шаг

### NWEV-INFRA-01 — offline contract probe выполнен, native integration BLOCKED

**VERIFIED_OPERATOR_OUTPUT (получен 2026-11-30):** Windows PowerShell вывод JSON для `action=infra01-offline-contract-probe`, run `NWEV21-20261123T130839Z-2100f6c96`, approved external-lab SHA `ab12cb61959066fe3f5b7ad12360e497441fabd1`. Результат: `ok=true`, `parent_pin_verified=true`, `frozen_tests_verified=574` (**файлов по SHA, не исполненных тестов**), `external_lab=true`, `no_writes=true`, `native_night_watch_routing_sealed_reference=true`.

**Review simulation без live-provider evidence:** `coderabbit_required=true`, `review_gate_pass=false`, `route=LOCAL_REVIEW_CODE_BLOCK`; причины: `CODERABBIT_REQUIRED_UNAVAILABLE`, `GIT_HELPER_UNAVAILABLE`, `IMPLEMENTER_UNAVAILABLE`, `PERSONA_NOT_CONFIGURED`. Результат sealed router — корректный fail-closed, не native independent review.

**Evolution preview:** `EvolutionWorkItem`, `EvolutionReleaseGateResult` прошли только `conservative_schema_subset_stdlib`; `status=PREVIEW_ONLY_NOT_PERSISTED_NATIVE_EVENTS`. Не созданы `EvolutionRun`, `EvolutionEvent`, `EvolutionAgentRequest`, `EvolutionAgentResult`, `EvolutionResourceLease`, `EvolutionMutationEvidence`, `EvolutionIndependentReviewEvidence` ввиду отсутствия доверенных доказательств.

**Оставшиеся блокеры:** `NATIVE_ROUTER_AND_OBSERVER_ABSENT_AT_PINNED_NF_BASE`, `INDEPENDENT_REVIEW_AND_CODERABBIT_LIVE_EVIDENCE_ABSENT`, `TOOLPROXY_EPOCH_CAPABILITY_AND_EXCLUSIVE_LEASE_UNVERIFIED`, `GENERATED_TEST_SANDBOX_UNVERIFIED`, `NATIVE_E2E_AND_ARCHITECTURE_APPROVAL_PENDING`, `DEBIAN_TARGET_ACCEPTANCE_UNAVAILABLE`. `dev_iterations_accepted=0`, `model_calls_authorized=0`, `native_runtime_connected=false`, `release=BLOCKED`, `publication=false`.

**Следующее действие:** `NWEV-INFRA-01_NATIVE_ADAPTER_IMPLEMENTATION`. По восстановленной истории прежнего чата был предложен read-only adapter `evolution_adapters/night_watch_readonly.py` с 15 тестами, но **нет полученного operator test output, сохранённого SHA или доказательства установки**; считать это лишь `PROPOSED / UNVERIFIED_ARTIFACT`, без PASS. Нужны минимальные NF-native adapters с явным сохранением review/ToolProxy/epoch/lease/sandbox BLOCKED, затем тесты/проверяемое evidence, до любых новых model calls.

### 2026-12-01 — запрос ASAP autonomous development; безопасный offline candidate

**Решение оператора:** запустить автоматическую разработку как можно скорее. Это подтверждает приоритет, но не предоставляет отдельного разрешения на cloud/model calls, bypass ToolProxy/epoch/lease либо release. Действующий `model_calls_authorized=0`; autonomous model execution **NOT_STARTED / BLOCKED_BY_GATES**.

**VERIFIED_LOCAL_OFFLINE_ARTIFACT:** создан кандидат `NWEV21_INFRA01_readonly_adapter_candidate.zip` (SHA256 `16085ae7f931035e895ebc301f4bb2444367105508b95cc7b833e9792bb36319`) с `noemaforge/src/evolution_adapters/nwev21_readonly.py` и `noemaforge/tests/test_nwev21_readonly.py`. Стандартный `py_compile` PASS; `unittest` 5/5 PASS на изолированном локальном кандидате. Это read-only projection из операторского probe в **blocked** `EvolutionWorkItem` и `EvolutionReleaseGateResult`, без emission и model calls. Кандидат **НЕ ЗАПИСАН в GitHub, НЕ установлен и НЕ NF-native E2E validated**. Не считать DEV-012 completed или самостоятельным runtime.

**Next (обновлено 2026-12-01):** код кандидата записан в отдельную ветку `codex/task-nwev21-infra01-readonly-20261201` от approved lab pin, commit `f22a4a19e782062f7bf3d1d8ba4f97c04f200a51`; создан **draft PR #357** в `release/0.33.0-dev`, без merge. Локально `py_compile` PASS и 6/6 offline unittest PASS; GitHub read-back обеих файлов PASS; CI (latest read: P0 status ledger SUCCESS, acceptance SUCCESS; Premerge quality gate QUEUED, Semgrep CE IN_PROGRESS — **не полный CI PASS**), независимый CodeRabbit/архитектурный review и native E2E НЕ подтверждены. Проверить current base drift: PR base `bf5053a0a93894e305097a510797a3252a51c9c0` отличается от approved lab SHA; compare: ahead=2, behind=1, merge-base=`ab12cb61959066fe3f5b7ad12360e497441fabd1` и изменения только двух добавленных файлов. Нельзя трактовать это как одобрение изменения NF integration target. `model_calls_authorized=0`, `native_runtime_connected=false`, `release=BLOCKED`, `publication=false`.

### 2026-12-01 — native source port + launch-preflight candidate (NOT STARTED)

**USER DIRECTIVE:** довести к запуску автоматической разработки; это разрешает безопасные изменения в отдельной review-ветке, но не отменяет отдельное разрешение на cloud/model calls, production integration, merge, release. `model_calls_authorized=0`; autonomous model execution **NOT_STARTED**.

**SOURCE_PRESENT / GitHub read-back verified:** feature branch `codex/task-nwev21-infra01-readonly-20261201` создана от exact lab pin `ab12cb61959066fe3f5b7ad12360e497441fabd1`; draft PR [#357](https://github.com/Sinev-Maksim/NoemaForge/pull/357), HEAD после снятия неработающего CI-workflow `19aa05d7c1e33ff592196d4a8d427dea0b68c6f4`. Перенесены без изменения байтов с `night-watch` @ `02d601419340e2bc681725324f57c38d3de07573`: `night_watch_routing_runtime.py`, `evolution_adapters/night_watch_readonly.py`, routing JSON schema и два regression test files; проверены Git blob SHA каждого. Это закрывает **source gap только в PR-кандидате**, но не доказывает native runtime deployment, live provider routing или независимый review.

**НОВЫЙ КОД:** `evolution_adapters/nwev21_readonly.py` (offline preview of 2 NF contracts, always blocked); `nwev21_prestart_runtime.py` (read-only repo ancestry, run/probe, native-contract and no-provider-routing checks; жёсткий `BLOCKED`, нет start command, `exit=2`); тесты отрицательных сценариев `test_nwev21_readonly.py`, `test_nwev21_prestart_runtime.py`. Исходный кандидат NWEV21 offline tests 6/6 PASS; **новый prestart и перенесённые исторические наборы targeted unit tests НЕ ПОДТВЕРЖДЕНЫ выполнением**. CI ранее (HEAD `88fced46a1281144230412138101e8e54417c4a2`) 4/4 existing workflows SUCCESS, но это не тот же exact candidate SHA. Экспериментальный отдельный workflow дал `startup_failure` без jobs (две конфигурации) и удалён из feature branch; не объявлять целевые тесты PASS. Current-head CI требует повторного подтверждения.

**Внешние границы:** ToolProxy из pinned NF использует Unix AF_UNIX; `exec.run` у исходной registry выключен, поэтому Windows-лаборатория не доказывает возможность исполнения native pipeline. A3 live independent reviewer + CodeRabbit, A4 ToolProxy/immutable epoch/capability/exclusive lease, A5 sandbox, A6 native E2E/architecture approval, Debian target acceptance остаются BLOCKED/UNKNOWN. `release=BLOCKED`, `publication=false`, `dev_iterations_accepted=0`.

**LOCAL OPERATOR TOOLING:** offline ZIP `NWEV21_Operator_ReadOnly_Preflight_20261201.zip`, SHA256 `bdb483c634956fa61d5d63ff474e2aaa944506d1fac81f8745bea51ee1179fff` содержит исторический user probe, Windows PowerShell read-only invocation и README; ZIP проверен на целостность. Не является разрешением на запуск модели.

**NEXT:** полный targeted offline unit run на clean lab checkout, живые native gate и reviewer evidence на exact candidate SHA, отдельные операторские разрешения на model calls + epoch/capability/lease после проверки. Не повторять prepare, не делать merge/release.

### 2026-12-01 — scoped native/offline CI and exact-SHA operator evidence package

**VERIFIED_GITHUB_CI, PR #357 exact head `56c0dc592c4f98338c713272ec711315750e9bb6`:** all four standard checks completed SUCCESS: Premerge quality gate run `46683349241`, acceptance `46683349294`, P0 status ledger `46683349630`, Semgrep CE `46683349482`. Additional targeted step in existing `.github/workflows/premerge-quality.yml` ran **44/44 native Night Watch tests** and **13/13 NWEV21 tests**, total **57/57 PASS**; supporting quality-gate job log `142770934908`. Initial targeted run on preceding SHA failed 2 NWEV21 cases because a missing/unavailable implementer provider was serialized as no provider observation; fixed by creating an explicit **unavailable, ineligible** implementer via `make_provider_state`, without promoting review status. Commit `56c0dc592c4f98338c713272ec711315750e9bb6` now passes; history of failure preserved.

**REVIEW STATUS:** GitHub reports zero independent PR reviews and zero review threads on PR #357 at last check. `CodeRabbit` and independent architecture review remain **BLOCKED/PENDING** despite 4/4 CI success.

**OPERATOR HANDOFF ARTIFACT:** `NWEV21_ExactSHA_Operator_Readiness_20261201.zip`, local SHA256 `4316602268bc043ecb66f54a67045bc7f7cb63c02d1c868c47160efb991a658b`; ZIP manifest/read-back and `sh -n` validation of Debian read-only script passed. Includes (a) Windows PowerShell exact Git HEAD/approved ancestor + legacy/NWEV unittest + fail-closed preflight; (b) Debian socket/service/sandbox binary observational script (no token access or runtime calls); (c) historical operator probe JSON and README. **Windows PowerShell execution RECEIVED 2026-12-02 (VERIFIED_OPERATOR_OUTPUT), Debian target observations NOT YET RECEIVED.** Scripts do not themselves certify capability, epoch, exclusive lease, sandbox isolation or target acceptance.

**Gates unchanged:** `model_calls_authorized=0`, `dev_iterations_accepted=0`, `native_runtime_connected=false`, `release=BLOCKED`, `publication=false`. Exact next action: operator executes isolated read-only check on existing lab checkout at SHA `56c0dc...` and Debian observation if available; independently verify NF-native reviewer, ToolProxy/Contract Epoch/capability/lease, generated-test sandbox and E2E; request separate explicit authorization before any model calls. No merge, production deployment or release.

### 2026-12-02 — Windows operator exact-SHA verification completed

**VERIFIED_OPERATOR_OUTPUT:** оператор передал полный вывод `NWEV21_Windows_ExactSHA_ReadOnly.ps1`, запущенного в отдельном Windows worktree для candidate SHA `56c0dc592c4f98338c713272ec711315750e9bb6`. Текстовый evidence — `Вставленный текст(20261202-171735).txt` в разговоре ChatGPT Project (частные пути не копируются в публичный GitHub). Результат: `test_night_watch_*.py` **44/44 PASS**, `test_nwev21_*.py` **13/13 PASS**, строка `NWEV21_WINDOWS_OFFLINE_CHECKS_PASSED` и read-only JSON `kind=NWEV21PrestartDiagnostic`, `run_id=NWEV21-20261123T130839Z-2100f6c96`, `approved_lab_sha=ab12cb61959066fe3f5b7ad12360e497441fabd1`. Внутри fixture негативный argparse usage stderr ожидаем и test PASS; не считать ошибкой CLI оператора.

**Preflight gates:** A0 exact approved Git ancestry **true**; A1 existing run/probe **true**; A2 native preview contracts + no-provider route **true**; `source.ok=true`, `source.failures=[]`. A3 live independent review **false**, A4 ToolProxy/Contract Epoch/capability/exclusive lease **false**, A5 sandbox **false**, A6 native E2E/target acceptance **false**, A7 release/publication **false**. На Windows `toolproxy_unix_socket_observed=false`, `sandbox_binary_available=false` — это ограничение Windows, не доказательство отсутствия сервисов на Debian. `model_calls_authorized=0`, `native_execution_started=false`, `status=BLOCKED`, `mode=READ_ONLY_NO_LAUNCH`. Сам probe не создаёт native events, не запускает Claude/Codex.

**GITHUB CHECK, 2026-12-02:** PR #357 — на момент проверки ни review submissions, ни review threads; ветка по сравнению с `release/0.33.0-dev` ahead 16 / behind 1, merge-base `ab12cb61959066fe3f5b7ad12360e497441fabd1`. Независимый CodeRabbit review **не подтверждён**. Прежняя CI-аттестация commit `56c0dc...` — 4/4 workflows SUCCESS (записана выше), но не равна live reviewer/target acceptance.

**NEXT without repeat (updated 2026-12-02):** НЕ выполнять заново Windows fixture/probe. **Debian observation DEFERRED:** по сообщению владельца накопитель хоста деградирует, OS недоступна; никаких диагностических запусков, тестов или установок на этот накопитель. Продолжить review PR #357 и read-only/offline разработку в здоровой Windows-лаборатории; при наличии отдельного исправного накопителя допустимо подготовить disposable WSL2/VM Linux **как лабораторную симуляцию**, не как Debian target acceptance. Реальные A4–A6 останутся BLOCKED до независимой аттестации изолированного Linux control plane и последующей стабильной целевой машины. В приоритете сохранение пользовательских данных на неисправном диске отдельно от NW-разработки. Никаких model calls, merge, release без отдельного разрешения.

### 2026-12-02 — Debian target temporarily unavailable due to storage failure

**USER_REPORTED (not independently hardware-verified):** Debian с NF сейчас недоступен; его диск деградирует. Это **новый операционный блокер** `DEBIAN_TARGET_HARDWARE_UNAVAILABLE`, а не результат проверки Debian-host. Прежняя отметка `BLOCKED_TARGET_UNAVAILABLE` сохраняется; никакие A4/A5/A6 или release gates не меняют статус на PASS.

**Safety / scope decision:** не предлагать загрузки, сканирования, fsck, тесты NVMe/HDD, восстановление ОС, запуск NW/NF, чтение токенов или другие операции, способные увеличивать нагрузку на проблемный накопитель, пока владелец не решит вопрос сохранения данных. Нет нового разрешения на cloud/model calls, merge, release, dangerous operations.

**NEXT available path:** Windows clean lab с подтверждёнными A0–A2 и 57/57 offline tests; exact-SHA PR #357 review/architecture work и корректировка неисполняемых контрактов. При необходимости для Unix-specific checks использовать **только отдельный исправный диск** и одноразовую WSL2/VM Linux среду; её результат фиксировать как `TEMP_LINUX_LAB_EVIDENCE`, **не** `DEBIAN_TARGET_ACCEPTANCE`. Возвращаться к native runtime/e2e только после восстановления надёжного storage/target и отдельных approval. Current `model_calls_authorized=0`, `native_runtime_connected=false`, `release=BLOCKED`, `publication=false`.

### 2026-12-02 — Windows-host pivot: isolated WSL2 lab on healthy disk

**USER_DIRECTIVE / design decision:** user has no access to the Debian NF host (failing storage) and explicitly requires running the automated-development stack on **Windows** instead. **Chosen feasible transport:** Windows 10/11 host with a disposable **WSL2 Ubuntu** distro whose VHDX and active ext4 Git worktree live on an operator-confirmed healthy Windows SSD. This is Linux inside Windows, not native Win32; preserves AF_UNIX ToolProxy expectations and permits systemd/sandbox functionality after verified configuration. Microsoft docs confirm `wsl --install --location`, WSL2 systemd support, and recommend the distro's Linux filesystem for Linux Git/Python. **Scripts do not directly access or diagnose the failing Debian disk; however Windows/WSL may enumerate or automount physically attached volumes. If the degraded disk is connected to this Windows machine, disconnect it safely before starting WSL2 or obtain expert isolation/automount assurance.** This changes the **proposed deployment/test target**; it does not waive Debian legacy release gates or approve WSL2 as a new release target.

**VERIFIED_LOCAL_ARTIFACT (not operator-executed):** `NWEV21_Windows_WSL2_Staging_20261202.zip`, SHA256 `a563eb3f2dfcd313af81e1c82dd5dcdd76d47f2cc2457e7f7eb5a354436a8358`, 7 payload files + SHA256 `MANIFEST.json` (8 archive entries), archive manifest readback PASS. Includes Windows PowerShell AST syntax self-check, read-only host inspection, opt-in WSL2 Ubuntu installer (fresh path only, 30 GiB free, explicit `-Install -ConfirmHealthyDisk`), opt-in Windows→WSL2 handoff, WSL2-stage shell script, historical sanitized operator probe, README. Installer invokes downloads ONLY when user explicitly executes opt-in; assistant did not install anything on Windows. The stage script copies pinned Git history **from existing Windows lab repo** to an isolated fresh WSL ext4 clone, checks SHA ancestry, runs 44+13 regression suites, ephemeral AF_UNIX kernel smoke, and existing NWEV prestart (must exit 2 with A0–A2 true, remaining BLOCKED). **No new `prepare`, no cloud/model invocations, NF services, tokens, merge/release, background launch** in package.

**LOCAL QA:** `bash -n` PASS; `--help` exit 0; unknown argument exit 2; invocation on non-WSL Linux failed closed with `NOT_WSL2_KERNEL` (exit 2). ZIP SHA256 manifest verified. **PowerShell syntax/execution on actual Windows NOT TESTED YET** (self-check included); **Ubuntu install, WSL2 runtime, AF_UNIX smoke, stage-tests on WSL2, native ToolProxy/capability/epoch/lease/sandbox and independent review NOT VERIFIED**. Cannot claim autonomous development is running. Existing exact-SHA PR #357 CI 4/4 PASS and user Windows operator 57/57 PASS remain valid for previous Windows source, *not* newly staged WSL2.

**NEXT:** user runs PowerShell `00_Windows_Parse_Scripts.ps1` then `01_Windows_WSL2_Inspect.ps1` with chosen healthy install path; if Ubuntu WSL2 missing, explicitly installs distro on healthy SSD (may require virtualization enable/reboot/network), then opts into `03_Windows_WSL2_Stage.ps1 -Stage -ConfirmHealthySourceDrive`; return evidence. After WSL2 tests, establish real NF ToolProxy/Contract Epoch/lease/sandbox, exact-SHA CodeRabbit/independent reviewer and new target architecture acceptance. **Remain** `model_calls_authorized=0`, `dev_iterations_accepted=0`, `native_runtime_connected=false`, `release=BLOCKED`, `publication=false` until live trustworthy evidence plus distinct permissions.

### 2026-12-02 — Windows WSL2 staging blocked by PowerShell signature policy (before script execution)

**VERIFIED_OPERATOR_OUTPUT:** пользователь из Windows PowerShell выполнил попытки `00_Windows_Parse_Scripts.ps1` и `01_Windows_WSL2_Inspect.ps1 -HealthyInstallLocation 'D:\\NF_LAB\\WSL2\\Ubuntu'` в распакованном каталоге `NWEV21_Windows_WSL2_Staging_20261202`; оба раза `PSSecurityException`, `FullyQualifiedErrorId=UnauthorizedAccess`, причина: скачанные `.ps1` не имеют цифровой подписи. Это **block before execution**. Нет evidence запуска или проверки WSL2, нет установки/изменения ОС, старые A0–A2 не меняются, A3–A7 remain BLOCKED.

**NEXT (proposed, not operator-executed):** сначала `Get-ExecutionPolicy -List`; проверить SHA256 скачанного ZIP `a563eb3f2dfcd313af81e1c82dd5dcdd76d47f2cc2457e7f7eb5a354436a8358`; после проверки `Unblock-File` строго на скриптах этого пакета (Microsoft RemoteSigned flow, no global policy changes); повторить parser/self-check and inspect. При effective `AllSigned`/`Restricted` или доменных MachinePolicy/UserPolicy не считать `Unblock-File` достаточным, сначала получить вывод policy; при корпоративном запрете не обходить администраторскую политику. **WSL2_INSTALL_NOT_STARTED**, `model_calls_authorized=0`, `native_runtime_connected=false`, `release=BLOCKED`.

### 2026-12-03 — WSL2 host-inspection result: virtualization prerequisite BLOCKED

**VERIFIED_OPERATOR_OUTPUT:** архив `NWEV21_Windows_WSL2_Staging_20261202.zip` SHA256 `a563eb3f2dfcd313af81e1c82dd5dcdd76d47f2cc2457e7f7eb5a354436a8358` соответствует ожидаемому; `00_Windows_Parse_Scripts.ps1` дал `PS_SCRIPT_PARSE_ALL_PASS` для `01_Windows_WSL2_Inspect.ps1`, `02_Windows_WSL2_Install_OptIn.ps1`, `03_Windows_WSL2_Stage.ps1`. `01_Windows_WSL2_Inspect.ps1` выдал `WSL_VERSION=2.4.11.0`, kernel `5.15.167.4-1`, Windows `10.0.26100.9711`; `wsl --status` при `WSL_COMMAND_EXIT=0` одновременно сообщает **`WSL2 не поддерживается текущей конфигурацией компьютера`**, требует `Платформа виртуальной машины` и BIOS/UEFI virtualization. Нельзя считать 0 exit доказательством WSL2 runtime.

**Observed:** `wsl --list --verbose` показывает только `docker-desktop Stopped 2` (не переиспользовать, не удалять). План размещения Ubuntu: диск D:, тип `Fixed`, 121 GiB available; `DISK_HEALTH=NOT_ATTESTED`. На этой проверке **не подтверждены** наличие Ubuntu, работающий WSL2, kernel launch, VMP state, UEFI virtualization state или hypervisor boot policy. Никаких install/stage/model calls; WSL2 `NOT_ATTESTED`, A3–A7 BLOCKED.

**NEXT read-only:** в административном PowerShell вывести `Get-WindowsOptionalFeature -Online -FeatureName VirtualMachinePlatform` и `Microsoft-Windows-Subsystem-Linux`, `Get-CimInstance Win32_Processor` с `VirtualizationFirmwareEnabled` и SLAT, `Get-CimInstance Win32_ComputerSystem` HypervisorPresent, `bcdedit /enum {current}` hypervisorlaunchtype; проверить до включения компонентов или возможной перезагрузки. Если VMP disabled — отдельное подтверждаемое включение + restart; если UEFI virtualization disabled — ручная настройка BIOS. Не обращаться к деградирующему Debian-диску. Никаких изменений native gate/auto-launch semantics.

### 2026-12-03 — Windows virtualization flags collected; feature state needs elevation

**VERIFIED_OPERATOR_OUTPUT:** пользователь запустил ручную диагностическую команду в **неповышенном** PowerShell, несмотря на первоначальную инструкцию открыть Administrator shell. `Get-WindowsOptionalFeature -Online -FeatureName VirtualMachinePlatform` и `Microsoft-Windows-Subsystem-Linux` завершились `COMException` с текстом «Запрошенная операция требует повышения». **Отсутствие результата не является Disabled**. `Get-CimInstance Win32_Processor`: `AMD Ryzen 7 3700X`, `VirtualizationFirmwareEnabled=True`, `VMMonitorModeExtensions=False`, `SecondLevelAddressTranslationExtensions=False`. `Get-CimInstance Win32_ComputerSystem`: `HypervisorPresent=True`. `bcdedit /enum '{current}' | Select-String 'hypervisorlaunchtype'`: совпадений нет (не считать `Off`, возможен параметр по умолчанию или недостаточность узкого фильтра). При уже активном гипервизоре возвращаемые WMI CPU virtualization-capability поля могут быть неинформативны; не объявлять Ryzen неспособным к SLAT по этим двум значениям. Безусловно подтверждена только включённая firmware virtualization и наличие гипервизора; exact root cause WSL2 unsupported ещё **UNKNOWN**.

**Verified docs / decision:** Microsoft WSL официально требует `VirtualMachinePlatform` enabled и virtualization. Для следующего шага достаточно **elevated read-only** `Get-WindowsOptionalFeature -Online -FeatureName VirtualMachinePlatform` плюс `Microsoft-Windows-Subsystem-Linux`; по желанию `bcdedit /enum '{current}'` и `wsl --status`, без `Enable-WindowsOptionalFeature` или `bcdedit /set`. Не предлагать BIOS toggle пока firmware virtualization True; `docker-desktop` не трогать. Если VMP Disabled — запросить отдельно согласие на включение компонента и возможный reboot после проверки совместимости. Не трогать неисправный Debian-диск. `WSL2_RUNTIME=NOT_ATTESTED`, `model_calls_authorized=0`, `native_runtime_connected=false`, `release=BLOCKED`.

### 2026-12-03 — elevated Windows feature check confirms VirtualMachinePlatform disabled

**VERIFIED_OPERATOR_OUTPUT:** пользователь открыл elevated PowerShell (`PS C:\\WINDOWS\\system32`) и выполнил `Get-WindowsOptionalFeature -Online -FeatureName VirtualMachinePlatform` + `Microsoft-Windows-Subsystem-Linux`. Результат **VirtualMachinePlatform=Disabled**, **Microsoft-Windows-Subsystem-Linux=Enabled**. Это устраняет предыдущую неопределённость (неповышенный PowerShell не имел прав) и подтверждает **конкретный WSL2 prerequisite blocker**, хотя не гарантирует, что других проблем запуска после исправления не будет. Ранее `VirtualizationFirmwareEnabled=True`, `HypervisorPresent=True`; BIOS выключенным не считать.

**Proposed next operator remediation only (NOT EXECUTED / NO APPROVAL TO ASSUME):** Elevated PowerShell: `Enable-WindowsOptionalFeature -Online -FeatureName VirtualMachinePlatform -All -NoRestart`; read back `Get-WindowsOptionalFeature -Online -FeatureName VirtualMachinePlatform`. Windows reboot (operator-initiated when safe) is generally required before functional WSL2; no command to force immediate reboot. After reboot `wsl --status`, `wsl --list --verbose`, then decide installation/staging in isolated WSL2 Ubuntu on healthy D:. Do not touch `docker-desktop`; failing Debian storage should be physically isolated when possible before Windows reboot. Microsoft WSL manual installation docs explicitly require enabled Virtual Machine Platform and reboot. **No evidence feature has actually been enabled or Windows restarted.** Previous Windows NWEV21 57/57 PASS/A0–A2 true remains unchanged; A3–A7 BLOCKED, model_calls=0, native runtime=false, release BLOCKED.

### 2026-12-03 — Windows WSL2 status no longer reports virtualization unsupported

**VERIFIED_OPERATOR_OUTPUT:** User supplied post-remediation elevated PowerShell `wsl --status` then `wsl --list --verbose`. Output contains `Распределение по умолчанию: docker-desktop`, `Версия по умолчанию: 2`, and the only listed distro `docker-desktop Stopped 2`. Crucially the previously observed `WSL2 не поддерживается текущей конфигурацией компьютера` warning **is absent**. This supports `VMP_PRECONDITION_ERROR_NOT_REPRODUCED` but **is not proof of running WSL2 kernel**, because no Linux distro was launched and an elevated Windows feature-state readback was not supplied. Do not claim Ubuntu already installed. No Ubuntu/NF services/model workloads running based on this evidence.

**NEXT operator action:** inspect the already verified operator package `NWEV21_Windows_WSL2_Staging_20261202.zip` SHA256 `a563eb3f2dfcd313af81e1c82dd5dcdd76d47f2cc2457e7f7eb5a354436a8358`. From its extracted Windows directory run dry-run `./02_Windows_WSL2_Install_OptIn.ps1 -HealthyInstallLocation 'D:\\NF_LAB\\WSL2\\Ubuntu'`; only when D: is confirmed healthy and failing Debian disk isolated, operator may consciously opt into `-Install -ConfirmHealthyDisk` (WSL distro download + storage writes; not performed by assistant). New Ubuntu distro will be separate from existing `docker-desktop`; verify via `wsl --list --verbose`, initialize using `wsl --distribution Ubuntu`, then validate `uname -r` and PID1 before stage. No force restart or Docker Desktop reuse. A3–A7 remain BLOCKED, `model_calls_authorized=0`, `native_runtime_connected=false`, `release=BLOCKED`.

### 2026-12-03 — binding owner correction: Windows native runtime, WSL2 superseded

**OWNER_DECISION (binding):** пользователь отверг WSL2/Ubuntu: «Наша задача не эмулировать Ubuntu, а начать полноценно работать под Windows». WSL2/Ubuntu/Linux VM installation and staging are no longer in scope for the Windows target. Preserve prior suggestions only as historical SUPERSEDED evidence. Do not touch Docker Desktop or failing Debian drive.

**SOURCE_INSPECTED:** NF platform_paths.py supports Windows directory defaults and Windows NWEV21 offline checks previously passed 57/57 on SHA 56c0dc592c4f98338c713272ec711315750e9bb6. However toolproxy.py uses Unix server, AF_UNIX client and Linux-specific runtime paths. sandbox.py has bwrap/podman/microVM and POSIX rlimits unavailable on Windows; host fallback is degraded. Pinned tool-registry.yaml explicitly disables exec.run. Actual privileged Windows ToolProxy/sandbox/epoch/lease/E2E is NOT connected. Microsoft supports WinSock AF_UNIX natively on Windows; NTFS ACL, capability tokens/Contract Epoch, exclusive lease, AppContainer/restricted tokens/Job Objects and independent review remain mandatory; no unauthenticated localhost TCP or unsandboxed subprocess replacement.

**IMPLEMENTED / SOURCE_PRESENT:** code draft PR #357 branch codex/task-nwev21-infra01-readonly-20261201 HEAD cb00f1a30e3895bc8fe0c13d480e6fe1008eb073 includes noemaforge/src/windows_native_toolproxy_transport.py (opt-in AF_UNIX local socket roundtrip only, zero runtime launch), noemaforge/tests/test_windows_native_toolproxy_transport.py (6 tests) and CI test invocation in .github/workflows/premerge-quality.yml. GitHub readback PASS. Local CI-host-type Linux algorithm tests 6/6 PASS + py_compile PASS; *not* an actual Windows WinSock host attestation. Current-head premerge targeted regression 63/63 PASS (Ubuntu CI only), acceptance and P0 SUCCESS; Semgrep SUCCESS (run `47149863108`). Pending: native Windows operator --smoke; keep this probe separated from privileged ToolProxy Handler.

**NEXT:** on known-good Windows NTFS volume create separate clean Git worktree to exact branch head, run Windows native py -3 -B noemaforge/src/windows_native_toolproxy_transport.py --socket-root <short-existing-private-directory> --smoke. This creates/deletes one ephemeral local test socket, no NF tools. After evidence implement secure NTFS ACL Windows-native server/client, AppContainer sandbox, real ToolProxy capability/epoch/lease and Windows-target NF E2E + reviewer. WSL2 not required or requested. A3–A7 remain BLOCKED; model_calls_authorized=0; native_runtime_connected=false; release BLOCKED.

### 2026-12-04 — Windows operator surfaced missing socket.AF_UNIX; fixed with native named pipes

**VERIFIED_OPERATOR_OUTPUT:** owner fetched candidate SHA `cb00f1a30e3895bc8fe0c13d480e6fe1008eb073` and detached clean worktree for Windows-native trial. Python probe reported `AF_UNIX_UNAVAILABLE` with `native_ipc_roundtrip_observed=false`, `status=BLOCKED`, `model_calls_authorized=0`. On user Windows Python: test suite of 6 yielded `FAILED (failures=1, skipped=1)`, remaining 4 PASS. The negative failure was test assumption bug: `test_probe_failure_never_attests_security` expected mock OSError path even when missing AF_UNIX prevented running smoke. Previous Linux GitHub CI 6/6 PASS was *not* Windows evidence, correctly superseded. No authorized model calls, no native NF ToolProxy execution.

**ROOT CAUSE / DECISION:** Windows WinSock may expose AF_UNIX at OS level but user's Python socket module does not export AF_UNIX. Python standard-library `multiprocessing.connection.Listener` and `Client` support Windows native Named Pipes (`family='AF_PIPE'`). Replaced AF_UNIX-only probe with named-pipe transport-only implementation; no WSL2, Ubuntu, Docker or TCP fallback. Static pipe name uses random UUID and ephemeral in-memory authkey only for smoke; no actual ToolProxy handler is bound. This API/authkey does NOT attest or substitute Windows pipe DACL/owner identity, capability token, Contract Epoch, exclusive lease, generated-test sandbox or CodeRabbit review.

**IMPLEMENTATION VERIFIED_GITHUB_SOURCE:** in code PR #357 branch codex/task-nwev21-infra01-readonly-20261201 HEAD `d5d36b7348e59b701e7bb37d317dcded28fc0afb`: updated `noemaforge/src/windows_native_toolproxy_transport.py` to `AF_PIPE` and `noemaforge/tests/test_windows_native_toolproxy_transport.py` to 8 fail-closed regression tests (Windows-only actual smoke, Linux tests use mocked negative/positive cases). Added separate Windows runner job to **existing** `.github/workflows/premerge-quality.yml` (no model/cloud provider calls; ordinary GitHub CI). All GitHub content readbacks PASS.

**VERIFIED_WINDOWS_CI (2026-12-04):** Windows runner job `145033402528` under Premerge run `47330735286` executed 8/8 tests PASS including `test_real_native_named_pipe_on_windows` that performs real `AF_PIPE` roundtrip on GitHub-hosted Windows Python 3.11. This is GitHub Windows host evidence, **NOT actual user's host, and NOT Windows NF ToolProxy gate approval**. Acceptance run `47330735663` and P0 run `47330735171` SUCCESS at first later check; Premerge run `47330735286` completed SUCCESS: Windows native job `145033402528` 8/8 PASS; Ubuntu quality job `145033798476` targeted suites 44/44 NW + 13/13 NWEV21 + 8/8 AF_PIPE checks (Linux suite includes one intentionally skipped Windows-only smoke), overall success. Acceptance and P0 also SUCCESS. Semgrep `47330735317` completed SUCCESS. All four standard workflows (Premerge, acceptance, P0, Semgrep) SUCCESS at exact HEAD `d5d36b7348e59b701e7bb37d317dcded28fc0afb`.

**NEXT (operator):** On existing clean detached Windows worktree from prior experiment, fetch new branch SHA `d5d36b7348e59b701e7bb37d317dcded28fc0afb`, verify FETCH_HEAD is exactly SHA, then checkout --detach exact SHA without touching dirty NF main. Execute `py -3 -B noemaforge/src/windows_native_toolproxy_transport.py --socket-root <current worktree> --smoke`, and 8 targeted Windows tests. Expected output `backend=AF_PIPE`, `native_ipc_roundtrip_observed=true` with `status=BLOCKED`, `model_calls_authorized=0`. If fails, report raw output and preserve fail-closed. Further real Windows native runtime requires NTFS pipe ACL, ToolProxy auth/epoch/lease, AppContainer/restricted-token sandbox, E2E and independent review. Model invocation remains forbidden absent explicit authorization.

### 2026-12-04 — owner Windows AF_PIPE PASS; transition to bounded Claude implementer and Codex reviewer lane

**VERIFIED_OPERATOR_OUTPUT:** owner's second true Windows source verification fetched exact SHA `d5d36b7348e59b701e7bb37d317dcded28fc0afb` into an isolated worktree. Probe returned `backend=AF_PIPE`, `failures=[]`, `native_ipc_roundtrip_observed=true`, `platform=win32`, `status=BLOCKED`, `model_calls_authorized=0`, `native_runtime_started=false`; targeted Windows tests `Ran 8 tests ... OK`. Supersedes earlier missing Python AF_UNIX failure. **Only transport mechanics PASS**; pipe ACL/identity, ToolProxy/Contract Epoch/capability/exclusive lease, generated test isolation, exact SHA review, native E2E and release remain BLOCKED.

**OWNER_DIRECTIVE:** stop repeating one-by-one operator manual steps. Use **Claude Code implementer** + **independent Codex reviewer** with source-linked inventory and bounded correction loop, entirely native Win32; continue to preserve AGENTS.md/CLAUDE.md role boundaries. This explicitly requests *external agent coding workflow* but does NOT grant model calls to NWEV21 internal NF-native runner or release permissions.

**SOURCE_PRESENT/GITHUB_PERSISTED:** staging branch `nw/windows-native-agent-lane-20261204` forked from confirmed code commit `d5d36b7348e59b701e7bb37d317dcded28fc0afb`; GitHub issue [#360](https://github.com/Sinev-Maksim/NoemaForge/issues/360) scopes initial AF_PIPE adapter+tests; stacked draft PR [#361](https://github.com/Sinev-Maksim/NoemaForge/pull/361) targets code PR #357 branch (NO merge). New `noemaforge/configs/windows-native-code-map.json` describes six high-risk areas and source paths with proposed owner roles and evidence; `noemaforge/tools/windows_native_code_inventory.py` creates deterministic read-only SHA256/AST/tag dependency map over Git-tracked files with coverage/skipped ledger and no secret content, saves outside repo; tests `noemaforge/tests/test_windows_native_code_inventory.py`. New `noemaforge/tools/Invoke-NW-Windows-AgentLane.ps1` provides opt-in single command with 2-round max, bounded turns/budget, Claude restricted file tool set, git path allowlist, tests, independent Codex read-only diff review and local evidence, without push/merge/release. Fixed staged error reporting, untracked diff inclusion via git add -N, typed BLOCKED when adapter or tests missing. Source and GitHub read-back verified. **No actual Claude/Codex executable invocation on user machine by ChatGPT yet**; CLI login and native one-shot run have NOT been observed, and no indirect agent invocation should be claimed.

**SAFETY OF TRIGGER:** existing `.github/workflows/autonomous-pipeline.yml` on `codex/**` pushes can trigger a `batch-counter` that dispatches `qa-version-bump.yml` on count threshold. To avoid unauthorized version/release-related action, staging branch uses `nw/**`, not triggering old auto review pipeline. A tightly scoped read-only Premerge quality `push` trigger for this staging branch tests scripts, not models or provider calls. No WSL, Docker, VM, unsafe host subprocess fallback or NF runtime execution. **Separate owner action is required to run local Claude/Codex external coding agents.**

**VERIFIED_CI:** staged branch head `8bcbadb890a3baf79f122e47b4aa78c912e23f4a` Premerge `push` run `47332564376` Windows job `145039651902` SUCCESS: **13/13** combined tests (8 native Windows AF_PIPE + 5 code inventory) and `PS_NATIVE_AGENT_LAUNCHER_PARSE_PASS`; Linux self-improvement UAT job `145039652301` SUCCESS. **Overall Premerge quality FAILED**, Linux quality job `145040057317` discovered preexisting/unrelated Admin GUI routing coverage assertion missing `/api/aat/run-all-pipelines` in machine inventory; the failing test was not disabled or misreported. Current staging HEAD `fcfb85e313fc0ca8d0963279e1118e691a612484` Premerge `47333104691`: Windows 13/13 and PowerShell AST PASS, UAT PASS, Ubuntu quality FAIL with same route-inventory mismatch, separately tracked issue #362. Windows operator external-agent end-to-end remains PENDING; NF-native A3–A7 BLOCKED.

**2026-12-04 SAFE-LANE QA UPDATE:** updated bounded launcher to allow a no-provider `DRY_RUN_ONLY` without requiring installed Claude/Codex CLIs. Staging HEAD `fcfb85e313fc0ca8d0963279e1118e691a612484` narrow Premerge push run `47333570324` Windows job `145043112149` **SUCCESS**: Windows test suite, PowerShell AST parse and **Windows launcher real offline dry-run PASS**. This confirms script inspection/init without model calls, but `-Run` external provider invocation remains **NOT EXECUTED** and authenticating the Windows-local CLIs remains unverified. **Final status for this head:** Premerge push run `47333570324` completed **FAIL** due the same reproducible unrelated Admin GUI route-inventory assertion `/api/aat/run-all-pipelines` (quality job `145043478327`); Windows job `145043112149` SUCCESS (13 native tests, PowerShell AST, real dry-run), UAT job `145043112667` SUCCESS. Issue #362 remains open. Do not claim overall CI PASS. Code draft PR #361 remains unmerged and stacked atop #357.

**NEXT:** no more manual AF_PIPE tests; run a single opt-in launcher from a fresh clean checkout of staging SHA only after checking actual `claude`/`codex` CLI and budget availability, capture local evidence. Codex advisory review is not external CodeRabbit exact SHA review and cannot release native gates. Track independent review, sandbox, ToolProxy permissions separately. No old `prepare`, model calls NF authorized=0, accepted NWEV21 iterations=0.

### 2026-12-04 — operator run stopped on assistant SHA typo, no agent calls

**VERIFIED_OPERATOR_OUTPUT:** Git fetched staging branch `nw/windows-native-agent-lane-20261204` successfully. The *previous assistant command* erroneously specified `$sha = 'fcfb85e313fc0ca8d0963279e1118e691a6124841a'` with extra trailing `1a`. Current GitHub PR #361 exact HEAD is `fcfb85e313fc0ca8d0963279e1118e691a612484` (40 hex chars). Comparison `FETCH_HEAD != $sha` threw `SHA_MISMATCH` before checkout or external Claude/Codex invocation. **This is command typo, not repository drift or a new native gate failure.** Next: in same PowerShell set correct `$sha`, compare already-fetched `FETCH_HEAD`, perform detached checkout if identical; then one controlled opt-in native Windows launcher. Do not fetch again solely because of this typo. Main dirty NF checkout untouched, `model_calls_authorized=0` for NF NWEV21, A3–A7 BLOCKED and release BLOCKED.

### 2026-12-04 — fixed PS5.1 NativeCommandError at Codex auth without weakening exit-code gates

**VERIFIED_OPERATOR_OUTPUT:** owner checked out SHA `fcfb85e313fc0ca8d0963279e1118e691a612484` successfully, then ran approved bounded external developer lane `Invoke-NW-Windows-AgentLane.ps1 -Run -ReviewRounds 2 -ClaudeMaxTurns 10 -ClaudeMaxUsdPerRound 3`. Output halted in initial authorization check: `codex.exe : Logged in using ChatGPT`; PowerShell reported `NativeCommandError` on `& codex login status *> $null` at line 40. This is native CLI stderr handling in **Windows PowerShell 5.1** with `$ErrorActionPreference='Stop'`. Message confirms Codex login status text, not proof of failed authentication. This occurred **before** the script creates a branch/worktree/evidence folder and before any Claude implementation or Codex review request. Do NOT count as agent run.

**GITHUB FIX:** staging branch `nw/windows-native-agent-lane-20261204` / stacked draft PR #361 HEAD `7ec2d0bc1c012df98860b1b7003f150d07a81c38` changes the launcher to central `Invoke-LoggedNative` wrapper for `claude auth status`, `codex login status`, actual Claude implementation and Codex review invocations, and Python unittest run. It temporarily sets `ErrorActionPreference=Continue` only around native command and captures stdout/stderr to local private log, then checks real `LASTEXITCODE`, restoring prior strict preference; **nonzero exit must still BLOCK**. Self-test explicitly runs Python code emitting stderr at exit 0 and stderr at exit 9, verifies both, clears intentionally nonzero global exit only after negative validation. Earlier no-provider dry-run still supported. No weakening of native NF gates.

**VERIFIED WINDOWS CI on this exact staging SHA:** Github Premerge push run `47336247932`, Windows job `145052247309` **SUCCESS**: Windows regression, PowerShell AST parse, genuine `shell: powershell` (PS5.1) stderr/exit-code self-test, and offline launcher dry-run. This CI did **NOT** call real Claude/Codex models, and auth/implementation/review on owner machine remain PENDING. Overall Premerge `47336247932` completed FAILURE caused by Ubuntu quality job `145052595753` missing Admin GUI route `/api/aat/run-all-pipelines` (#362); Windows job `145052247309` and UAT `145052248022` SUCCESS. No NF security gate promotion.

**NEXT:** user can fetch exact staging SHA `7ec2d0bc1c012df98860b1b7003f150d07a81c38` into existing clean isolated Windows `nw_native_cb00` and execute one bounded `-Run` (no repeated prepare). External agent dev call was explicitly requested by owner but not executed by assistant; NF native `model_calls_authorized=0`, A3–A7 BLOCKED, native runtime=false, release BLOCKED. No changes to dirty main NF, no WSL2 or degraded Debian volume.

### 2026-12-04 — Claude invocation reached and failed in first bounded native Windows agent round

**VERIFIED_OPERATOR_OUTPUT:** owner checked out code staging HEAD `7ec2d0bc1c012df98860b1b7003f150d07a81c38`; launcher `Invoke-NW-Windows-AgentLane.ps1 -Run` passed Claude/Codex login checks, created a fresh local git branch and worktree `nw-agent/windows-20261204T124314`, then printed `CLAUDE_IMPLEMENTATION_ROUND=1` and exited `CLAUDE_FAILED_ROUND_1`. The current runner records output in `%LOCALAPPDATA%\\NoemaForge\\agent-runs\\20261204T124314\\claude-1.json` plus `run-report.json`. **Tool did not receive these local files**. Thus **actual reason UNKNOWN**; cannot conclude unsupported CLI flags, credits, permissions, model response, generated code, cost, or provider call success. An external Claude CLI invocation was attempted, but no successful implementation or Codex review is evidenced; do not state zero external model charges or zero edits. Do NOT discard/recreate this worktree until checking `git status` and existing evidence.

**ROOT-CAUSE TRIAGE from official Claude CLI reference (external research, not host evidence):** the launcher requests `--restricted` (requires Claude Code v2.1.248 or later) and `--permission-prompts none` (requires v2.1.259 or later); unsupported flags, auth, billing, provider, or policy errors remain plausible pending actual local log. Do not silently drop `--restricted`, allow unrestricted tools or bypass permissions to force success. Operator requested autonomous external agents, but CLI failure is fail-closed.

**GITHUB SOURCE IMPLEMENTED:** stacked draft #361 branch `nw/windows-native-agent-lane-20261204` now has `noemaforge/tools/Inspect-NW-Windows-AgentRun.ps1`: read-only local diagnostic keyed by safe RunId. It inspects only last 300 lines of local Claude log to **classify** errors; outputs schema, version and supported flags (read-only `claude --version`/`claude --help`), original source SHA, worktree exact HEAD/dirty file count, attempted provider/reviewer counters. It NEVER outputs raw agent log or secrets and NEVER calls models. Native Windows CI test feeds synthetic log including fake private marker and asserts it cannot leak. Launcher now preflights required Claude flags BEFORE creating a new worktree and on future fatal provider errors emits read-only classified diagnostic. Current staging HEAD `8284cb6bbc9f7320eed7a4ed0b92ea225b1c0ec4`: exact-head GitHub Premerge push run `47337365150` **FAIL overall** (same independent Admin GUI route `/api/aat/run-all-pipelines` under issue #362, Linux quality job `145056412775` FAILURE), but **Windows job `145056057062` SUCCESS**: 13/13 Windows-native + inventory tests, PowerShell 5.1 stderr test, confidential-safe synthetic Claude-log inspector, offline dry-run; UAT job `145056056674` SUCCESS. This does NOT prove Claude/Codex user-host CLI task success.

**NEXT:** obtain single private-safe inspector JSON for **existing** run `20261204T124314` (not rerun `-Run` yet). Then correct confirmed cause, resume/check saved partial edits without duplicate model spend and independent Codex review. Preserve native Windows only, dirty main checkout untouched, no WSL; A3–A7 BLOCKED, NF model_calls=0, native runtime=false, release BLOCKED.

### DEV-012–DEV-020 — пересмотренный **план**, не выполненные задачи

| DEV | Предлагаемая цель | Минимальный gate |
|---|---|---|
| 012 | Exact NF source anchor и явный selector EXTERNAL_OPERATOR_LAB / NF_NATIVE | Approved SHA + policy pins; без native-claims в lab |
| 013 | Legacy Night Watch + NWEVX → NF Evolution event projection | Типизированные события, дедупликация, только read-only legacy |
| 014 | Native provider/review routing и CodeRabbit | Same-SHA независимость, quality, no-self-review, blocked≠pass |
| 015 | Раздельные call/product/control/iteration ledgers | Monotonic accounting, crash-safe, no double count |
| 016 | Native Dev Team / ToolProxy execution adapter | Capability+epoch, operator approval, exclusive lease |
| 017 | Git worktree + immutable regression policy | Ancestry, frozen SHA, отрицательные scope tests |
| 018 | NF-native evidence и batch checkpoint | 9 kinds schema, trusted provenance, release blocked |
| 019 | Interrupted-run replay + cumulative handoff | No stale review, unknown outcome reserved, old history unchanged |
| 020 | Native integration E2E / fault injection / target blocker | Cross-module tests, truthful Debian/PR status, no publish |

План в файле `NWEV_DEV012_020_NF_NATIVE_RESCOPED.json` имел `PROPOSED_NOT_AUTHORIZED`. Выполнение не начинается до действительного прохождения gate A0–A6 и отдельного бюджета новых модельных вызовов.

### Текущая матрица gates

| Gate | Состояние на 2026-11-23 |
|---|---|
| A0 Exact Git base | **PASS для EXTERNAL_OPERATOR_LAB**, не NF-native/production |
| A1 Real Git ancestry / clean lab workspace | PASS на созданном NWEV21 |
| A2 Девять NF Evolution schema kinds | AVAILABLE; пока нет полного native end-to-end evidence |
| A3 Native reviewer/CodeRabbit | PENDING / BLOCKED |
| A4 ToolProxy + immutable epoch + exclusive lease | BLOCKED_NOT_CONNECTED |
| A5 Sandbox for model-written tests | BLOCKED_NOT_PROVEN |
| A6 Native E2E / acceptance | PENDING |
| A7 Release/publish | BLOCKED / false |

## 8. Как продолжать работу из нового чата/сессии

1. Читать `NW_CONTEXT.md`, затем актуальные `AGENTS.md`, `PROJECT_CONTEXT.md`, `ARCHITECTURE.md`, policy и run state. **Этот файл — handoff, не substitute для исходных доказательств**.
2. Уточнять, на какой поверхности находится изменение: архив `current/`, исправленный candidate, `night-watch` branch, `release/0.33.0-dev`, внешний лабораторный NWEVX/NWEV21 или установленный Debian runtime. Не смешивать их.
3. Проверять актуальный SHA/состояние через read-only команды; не предполагать, что GitHub ref всё ещё соответствует записанному SHA. Принимаемый commit pin неизменен, имя ветки может сдвигаться.
4. INFRA-01 offline probe уже выполнен по operator output 2026-11-30; **не повторять его без причины**. Продолжить `NWEV-INFRA-01_NATIVE_ADAPTER_IMPLEMENTATION` в отдельной лабораторной поверхности, начиная с проверки наличия/тестирования adapter и exact SHA, без изменений dirty checkout.
5. После этого проектировать **минимальные NF-native adapters**, переиспользуя существующие механизмы и записывая FAIL/BLOCKED честно; не запускать модельный цикл без отдельного разрешения.
6. На каждом следующем цикле проверять freeze/architecture/review/trust boundary, точную Git ancestry и global worker ограничение.

## 9. Индекс источников (не равно live-аттестации)

**GitHub (каноническая читаемая база):**
- `AGENTS.md`; `noemaforge/docs/reference/PROJECT_CONTEXT.md`; `noemaforge/docs/architecture/ARCHITECTURE.md`.
- `noemaforge/src/code_evolution_loop.py`, `dev_team_runtime.py`, `dev_bounded_loop_runtime.py`, `code_qa_runtime.py`, `safe_worktree_evolution_runtime.py`, `evolution_execution_contracts_runtime.py`, `toolproxy.py`, `epoch.py`.
- `noemaforge/contracts/evolution_*.schema.json`; `noemaforge/configs/docs-hygiene-policy.json`.
- Branch `night-watch`: `noemaforge/src/night_watch_routing_runtime.py` и `noemaforge/src/evolution_adapters/night_watch_readonly.py`. На дату аудита 2026-11-17 ветка была `02d601419340e2bc681725324f57c38d3de07573`.

**Локальные пользовательские evidence/artifacts (не коммитить их содержимое в публичный репозиторий):**
- `NoemaForge-NightWatch.rar`; `NWEV_Native_NightWatch_Audit_2026-11-17.md`; `NWEV_NF_NightWatch_BridgeV2_Compatibility_Audit_2026-11-17.md`.
- `NWEV_9of9_Code_Review.zip`; `NWEV_CYCLE_001_EXTENDED_CHECKPOINT_2026-11-13.md`; `NWEV_DEV012_020_NF_NATIVE_RESCOPED.json`.
- `NWEV21_NF_Native_Execution_Pack.tar` / `.zip`; `NWEV21_INFRA01_Probe.py`; их манифесты/QA и соответствующий локальный run state.

**Степени достоверности:**
- `VERIFIED_OPERATOR_OUTPUT` — дословный вывод оператора о реально выполненной команде;
- `VERIFIED_OFFLINE_ARTIFACT` — локально сверенная копия файла/хеш/тест;
- `SOURCE_PRESENT` — код существует в конкретной ветке/SHA, **не** доказано его подключение или deployment;
- `DOCUMENTED_POLICY` — требование из политики; не равно runtime enforcement;
- `PROPOSED` — проектное решение/следующая задача;
- `BLOCKED` / `UNKNOWN` — не подменять выводом PASS.

## 10. Правило обслуживания NW_CONTEXT.md

**После каждого запроса пользователя** в части Night Watch выполнить короткую контрольную проверку: появились ли новые факты (вывод команд, SHA, run/stage, test/review results), согласованные решения, изменения архитектуры, новые блокеры или изменился следующий шаг? При необходимости **обновить этот же документ**, а не создавать отдельный контекстный файл.

- Изменять верхнее «Краткий текущий статус», соответствующий тематический раздел и журнал изменений ниже.
- Для каждого нового утверждения указать дату, конкретный run/SHA/evidence и статус проверки; результаты model-generated mock не объявлять live.
- В случае конфликта старой и новой информации сохранять историю с пометкой `SUPERSEDED`, а не бесследно переписывать предыдущий verdict.
- Избегать дублирования: новые алгоритмы/контракты должны ссылаться на канонические NF-файлы, а не копировать их целиком. Не коммитить токены, сырые логи, списки секретов, приватные имена/адреса.
- Изменения создавать на отдельной ветке и проводить через review/PR. Не коммитить напрямую в `main` или защищённые release-ветки, не делать automatic merge. Поддержка контекста **не даёт разрешения** на cloud calls, публикацию или release.
- Если запрос не касается Night Watch и не меняет связанный контекст, достаточно проверки без пустого коммита.

### Журнал контекста

| Дата | Изменение | Evidence / решение |
|---|---|---|
| 2026-12-02 | Debian-host недоступен из-за деградирующего диска (сообщение пользователя); диагностика/запуск на нём отложены ради сохранности данных. Перенос следующего этапа на здоровую Windows lab и independent PR review; временная Linux VM/WSL2 не является target acceptance. | USER_REPORTED, hardware not independently verified; `DEBIAN_TARGET_HARDWARE_UNAVAILABLE`, A3–A6 BLOCKED, model_calls=0, no merge/release. |
| 2026-12-04 | Exact-head Windows CI passed private-safe local Claude failure classifier and agent dry-run; full Premerge blocked by independently tracked Admin GUI route inventory failure. | Code PR #361 HEAD `8284cb6bbc9f7320eed7a4ed0b92ea225b1c0ec4`, push run `47337365150`, Windows job `145056057062` SUCCESS, UAT `145056056674` SUCCESS, Linux quality `145056412775` FAIL issue #362. |
| 2026-12-04 | External Claude implementer was attempted once at Windows-native run `20261204T124314` after isolated worktree creation, but exit nonzero `CLAUDE_FAILED_ROUND_1`; actual local log not available to assistant, cost/source edits UNKNOWN. Added read-only sanitized run inspector and fail-closed Claude CLI flag preflight. | Operator PowerShell stdout; GitHub draft PR #361 new inspector and Windows CI synthetic privacy test, exact head pending CI; Codex review not attempted, NF A3–A7/release BLOCKED. |
| 2026-12-04 | Native Windows operator launcher blocked by PowerShell 5.1 wrapping informational Codex stderr as NativeCommandError. Repaired scoped native invocation wrapper (auth, models, tests) with nonzero-exit gate preserved; Windows PS5.1 CI regression + dry-run PASS. | Verified operator output at `codex login status` before worktree/model calls. Draft PR #361 HEAD `7ec2d0bc1c012df98860b1b7003f150d07a81c38`, run `47336247932`, Windows job `145052247309` SUCCESS; A3–A7/release BLOCKED, NF model_calls=0. |
| 2026-12-04 | Staging branch fetch successful but assistant-provided hardcoded SHA included extra `1a`, triggering safe `SHA_MISMATCH` before checkout. | Verified operator PowerShell output and live PR #361 HEAD `fcfb85e313fc0ca8d0963279e1118e691a612484`; no external agents invoked; corrective step is local SHA reassignment/FETCH_HEAD compare. |
| 2026-12-04 | Native Windows agent-lane script dry-run tested on real GitHub Windows runner without providers; PASS. | Head `fcfb85e313fc0ca8d0963279e1118e691a612484`, run `47333570324`, Windows job `145043112149` SUCCESS (13 native tests, parser, no-provider DRY_RUN). Local Claude/Codex agents not launched; Linux gate issue #362 still open. |
| 2026-12-04 | New Windows agent-lane head `ebb7f4d` Windows runner 13/13 PASS + PowerShell parse PASS, UAT PASS, but overall CI FAIL on preexisting Admin GUI route inventory; issue #362 opened. | Premerge `47333104691`, Windows `145041524775` SUCCESS, UAT `145041525221` SUCCESS, Linux quality `145041895526` FAILURE: `/api/aat/run-all-pipelines` mismatch. Claude/Codex user-host CLI not executed; native gates remain BLOCKED. |
| 2026-12-04 | Owner AF_PIPE Windows run 8/8 PASS; requested Claude implementer + Codex reviewer with codebase mapping in one bounded native Windows lane; created issue #360, stacked draft PR #361, inventory/test/opt-in launcher. | Verified operator AF_PIPE output on source SHA `d5d36b...`; Windows CI job `145039651902` 13/13 PASS + PowerShell parse; premerge overall FAIL due Admin GUI route inventory unrelated, new current HEAD `b2d0ae8...` pending; Claude/Codex actual launch NOT_ATTESTED; NWEV21 model_calls=0. |
| 2026-12-04 | Updated Windows AF_PIPE candidate Premerge CI completed SUCCESS, including 8/8 genuine Windows runner tests and Ubuntu quality gate 44+13+8. | Premerge `47330735286` SUCCESS; Windows job `145033402528`, Ubuntu quality job `145033798476`; Semgrep pending at latest check; user Windows host run still pending. |
| 2026-12-04 | User's native Windows Python lacks `socket.AF_UNIX`; original transport probe blocked, 1 targeted test failed and 1 skipped. Replaced with Windows Named Pipes `AF_PIPE`; Windows-hosted CI confirms 8/8 including real pipe roundtrip, user retest pending. | SOURCE HEAD `d5d36b7348e59b701e7bb37d317dcded28fc0afb`, Premerge run `47330735286`, Windows job `145033402528`; NF ACL/epoch/lease/sandbox/review A3–A7 BLOCKED, model_calls=0. |
| 2026-12-03 | Windows-native transport probe candidate current-head Premerge CI SUCCESS, all targeted suites 63/63 PASS (44 NW + 13 NWEV21 + 6 native-transport algorithm). | Code HEAD `cb00f1a30e3895bc8fe0c13d480e6fe1008eb073`, quality run `47149862763`, job `144408495548`; actual Windows WinSock smoke/ACL/epoch/lease/sandbox/model review remain BLOCKED. |
| 2026-12-03 | Owner superseded WSL2/Ubuntu target; now Windows-native only. Added WinSock AF_UNIX transport-only probe, 6 regression tests and CI invocation to code PR #357. | OWNER_DECISION; HEAD `cb00f1a30e3895bc8fe0c13d480e6fe1008eb073`, GitHub readback PASS, local tests 6/6 PASS (Linux algorithm only); native Windows operator test + ToolProxy/ACL/AppContainer/lease/epoch/review BLOCKED; model_calls=0. |
| 2026-12-03 | WSL `--status` no longer prints unsupported virtualization after VMP remediation; only default `docker-desktop Stopped 2` is listed. Ubuntu/kernel NOT YET LAUNCHED. | Operator PowerShell output `wsl --status`, `wsl --list --verbose`; next dry-run opt-in Ubuntu installation in healthy D:; no target acceptance, A3–A7 BLOCKED/model_calls=0. |
| 2026-12-03 | Elevated Windows PowerShell feature inspection confirms `VirtualMachinePlatform=Disabled`, `Microsoft-Windows-Subsystem-Linux=Enabled`; concrete prerequisite blocker for WSL2 found. | VERIFIED_OPERATOR_OUTPUT; next opt-in admin enable VMP with NoRestart, status readback then operator reboot; not yet executed, no models, release BLOCKED. |
| 2026-12-03 | Non-elevated Windows feature inspection failed with elevation-required COMException; CPU firmware virtualization True and HypervisorPresent True, but VMP feature state UNKNOWN; no proof of disabled SLAT or boot hypervisor. | Operator Win32_Processor/Win32_ComputerSystem/BCDEdit stdout; next elevated read-only VMP/WSL features query. WSL2 runtime NOT ATTESTED; A3–A7 BLOCKED. |
| 2026-12-03 | Windows PowerShell execution issue resolved for WSL2 staging: ZIP SHA match and 3 PS1 parsers PASS. WSL installed, but host says WSL2 unsupported current VM configuration; existing docker-desktop stopped; Ubuntu not yet present. | Operator `01_Windows_WSL2_Inspect.ps1` output: WSL 2.4.11, Windows 26100.9711, D: 121 GiB, `WSL2_RUNTIME=NOT_ATTESTED`; inspect VMP/UEFI/hypervisor flags next; A3–A7 BLOCKED, model_calls=0. |
| 2026-12-02 | Windows WSL2 bootstrap scripts cannot start: PowerShell blocks unsigned downloaded PS1 files with PSSecurityException before parser and inspect; no WSL status captured. | Operator PowerShell output for `00_Windows_Parse_Scripts.ps1` and `01_Windows_WSL2_Inspect.ps1`; inspect effective ExecutionPolicy then verify ZIP SHA and unblock only reviewed scripts if permissible; no model calls/install. |
| 2026-12-02 | По требованию пользователя переносим подготовку автономного NW/NWEV на Windows-хост через изолированный WSL2 Ubuntu на здоровом диске; создан локальный opt-in пакет (установка/стейджинг не выполнялись). | ZIP SHA256 `a563eb3f2dfcd313af81e1c82dd5dcdd76d47f2cc2457e7f7eb5a354436a8358`; bash -n / non-WSL refusal verified; WSL2/PowerShell execution NOT VERIFIED, A3–A7 BLOCKED, model_calls=0. |
| 2026-12-02 | Получен Windows operator exact-SHA read-only output: native NW 44/44 PASS, NWEV21 13/13 PASS, A0–A2 true, status BLOCKED; Debian review/ToolProxy/lease/sandbox/E2E остаются заблокированы. | Candidate SHA `56c0dc592c4f98338c713272ec711315750e9bb6`, run `NWEV21-20261123T130839Z-2100f6c96`; `NWEV21_WINDOWS_OFFLINE_CHECKS_PASSED`; 0 new model calls, no native launch, GitHub PR #357 reviews=0. |
| 2026-12-01 | NWEV21 target CI исправлен, exact head `56c0dc...` получил 4/4 штатных workflow SUCCESS и 57/57 целевых тестов (44 native NW + 13 NWEV21). Подготовлен exact-SHA operator ZIP. | Premerge run `46683349241` / job `142770934908`; PR #357 reviews=0; operator ZIP SHA256 `4316602268bc043ecb66f54a67045bc7f7cb63c02d1c868c47160efb991a658b`; A3-A6 BLOCKED, model_calls=0. |
| 2026-12-01 | Native router/observer (5 pinned source/tests/schema files) портированы в draft PR #357; создан prestart diagnostic без model launch. | Branch HEAD `19aa05d7c1e33ff592196d4a8d427dea0b68c6f4`, source blobs matching historical `02d601...`; локальный preflight ZIP SHA256 `bdb483...`; targeted new tests и native gates PENDING/BLOCKED, model_calls=0. |
| 2026-12-01 | NWEV21 INFRA-01 read-only projection candidate записан в кодовую ветку и открыт draft PR #357, без интеграции и без модельных вызовов. | Branch `codex/task-nwev21-infra01-readonly-20261201`, exact ancestor `ab12cb61959066fe3f5b7ad12360e497441fabd1`, head `f22a4a19e782062f7bf3d1d8ba4f97c04f200a51`; GitHub file read-back PASS, offline 6/6 PASS, CI pending, target branch SHA drift, all native gates BLOCKED. |
| 2026-12-01 | Пользователь приоритизировал ASAP автоматическую разработку; создан локальный offline read-only adapter candidate (5/5 тестов + py_compile PASS), без GitHub code persistence и без запуска автономной модели. | ZIP SHA256 `16085ae7f931035e895ebc301f4bb2444367105508b95cc7b833e9792bb36319`; native/toolproxy/review gates BLOCKED, model_calls_authorized=0. |
| 2026-11-30 | Принят operator-output offline probe INFRA-01: pin/freeze verified, read-only, simulated NW routing fail-closed, два schema preview без native event emission; следующий шаг native adapter implementation. | `NWEV21-20261123T130839Z-2100f6c96`, lab base `ab12cb61959066fe3f5b7ad12360e497441fabd1`; 0 accepted iterations/0 calls, native runtime false, release BLOCKED. Adapter/15 tests из истории — только UNVERIFIED/PROPOSED. |
| 2026-11-23 | NWCTX-SMOKE-20261123-01: WRITE/UPDATE persistence smoke test; защита от устаревшей версии PASS. | Первый write commit `81c0bb255bf7a6459a312ff668e3bcb08fb81217` подтверждён read-back (blob `30394c09a73cb831d0c70a181c4c82d5d7b4c678`). Повторная запись с устаревшим blob `9cd962a6a18109769d88fb68ad81a1140785784e` отклонена GitHub HTTP 409, состояние осталось неизменным. Второе обновление — этот commit; резервный Project-снимок требует обновления отдельно. |
| 2026-11-23 | Уточнено назначение: межчатовый хранитель контекста ChatGPT Project «ОС_ИИ», а не только GitHub-файл. Добавлен протокол start-of-chat/end-of-turn, Source of Truth, Project Instructions и контроль drift снимков. | Прямое решение пользователя; на момент первоначальной проверки Project-файл не был обнаружен; позднее подтверждена его доступность. |
| 2026-11-23 | Инициализирован единый `NW_CONTEXT.md`. Сведены Native NW, NF contracts, DEV-001..011, v2 NO-GO, NWEV21 run и INFRA-01. | Пользователь явно потребовал вести файл; исходники и выводы перечислены выше. |

---
**Контроль перед любыми следующими действиями:** реальный run `NWEV21-20261123T130839Z-2100f6c96` остаётся `PREPARED_INTEGRATION_BLOCKED`; `model_calls_authorized=0`; `release=BLOCKED`. Это не ошибка, а корректное состояние безопасности.
