# NW_CONTEXT — Night Watch × NoemaForge

> **Назначение:** накопительный, проверяемый контекст части NoemaForge, связанной с Night Watch (NW), его автономным циклом разработки (NWEV), интеграцией с NF и текущими ограничениями. Читать перед продолжением работ по NW.  
> **Последняя содержательная сверка:** 2026-12-05 (Windows external Claude/Codex lane; baseline NWEV21 сохраняется от 2026-11-23). **Статус документа:** working context / не release-evidence и не замена канонических NF-политик.  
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

## 1. Краткий текущий статус (2026-12-04; NWEV21 baseline от 2026-11-23)

| Слой | Состояние и evidence |
|---|---|
| Основной NF checkout пользователя | Dirty, не трогать; на Windows существует отдельная клонированная лабораторная копия. |
| База лаборатории NF | `release/0.33.0-dev` @ `ab12cb61959066fe3f5b7ad12360e497441fabd1`. Это **approved exact SHA только для EXTERNAL_OPERATOR_LAB**, не production integration approval. |
| Родительский цикл NWEVX | `NWEVX-20261115T145907-9bcd6f2eb0`; стадия `NINE_COMPLETED_CHECKPOINTED`, DEV-003…011 = 9 принятых advisory-итераций; 32/32 модельных вызова. |
| Родительский checkpoint | Git HEAD `5306d41a92f7c35ba38def068ab4ce8e70efa6a2`; checkpoint SHA256 `c42c2fc2bb985a5f7015881f04db6e617220bc07f4116a7b927ae0ac7cebd756`. |
| Подготовленный NWEV v2.1 run | `NWEV21-20261123T130839Z-2100f6c96`, `PREPARED_INTEGRATION_BLOCKED`; native Git ancestry сохранена, workspace CLEAN, freeze verified: **574 файла тестов по SHA**, а **не 574 выполненных теста**. |
| Разрешение модельных вызовов в NWEV21 | `model_calls_authorized=0`. Новые Claude/Codex-вызовы не разрешены этим preflight. |
| Реальный NF-native runtime | `native_runtime_connected=false`. Нет подтверждённых ToolProxy/epoch/lease, независимого review, CodeRabbit и sandbox. |
| Release и публикация | `release=BLOCKED`, `publication=false`. Debian target acceptance = `BLOCKED_TARGET_UNAVAILABLE`. |
| Текущая ближайшая задача | `NWEV-INFRA-01`: read-only native contract/review probe на подготовленном run; после него — настоящая интеграция, а не повторный `prepare`. |
| Windows external lane (отдельно от NWEV21) | Draft [#357](https://github.com/Sinev-Maksim/NoemaForge/pull/357) → Draft [#361](https://github.com/Sinev-Maksim/NoemaForge/pull/361); `nw/windows-native-agent-lane-20261204` @ `8331186ec118b44503cee1d030efb288e920cf44`. Windows `AF_PIPE` smoke подтверждён оператором 8/8 на `d5d36b7`; это не NF-native authorization. |
| Частичный Claude run 2026-12-04 | `20261204T183722` на source `899b5dfc55f1911aa4a8094db9cff6f5e60fce54`: `error_max_turns`, 11 turns, API duration 304195 ms, CLI-estimated USD 1.383748, 2 локально изменённых файла; `DIRTY_PRESERVE`. Не повторять Claude без отдельного разрешения. |
| Независимый Codex review этого run | Одна попытка сохранена; read-only диагностический вывод оператора на `8331186`: `MODEL_NOT_FOUND`, logged/config model id `gpt-5.5`, лог 2524 байта/47 строк; verdict-файл отсутствует, exit code прежним контроллером не сохранён, `REVIEW_BLOCKED`. Модельная доступность не подтверждена; новых вызовов не разрешено. |
| Новый ручной follow-up 2026-12-05 | `PARTIAL_CODE_PRESERVED` / SHA256 обоих файлов подтверждены; интерактивный `codex` сообщил о потенциально продолжающемся task; повреждённый paste создал новую attempt directory, но `CODEX_EXIT` и `REVIEW_STATUS` не зафиксированы. Вызов Codex CLI возможен, доставка/оплата и verdict UNKNOWN. `gpt-6.2-astra` / `xhigh` — выбранное пользователем предпочтение, не доказанный access. |
| 2026-12-05 — второй подтверждённый Codex review | Оператор запустил `NW-Resume-Codex-Review-v2.ps1 -Review -Model gpt-6.2-astra -Effort xhigh -ConfirmedAgentsInactive`; явно подтвердил `ALL_CODEX_TASKS_INACTIVE` и `AUTHORIZE_ONE_CODEX_REVIEW`. Результат **`CODEX_EXIT=0` и `REVIEW_STATUS=ADVISORY_FAIL_BLOCKERS_REMAIN`**, каталог `codex-review-attempt-7eb2a3fe997143dfbf916ca1f23c335b` в локальном evidence `20261204T183722`. SHA/AST precheck PASS, `SOURCE_PRESERVED`, старый review не перезаписан. Это реальный независимый *advisory* verdict FAIL, но текст `verdict.md` ещё не предоставлен, поэтому содержание и критичность блокеров пока `NOT_INSPECTED`. Доступ к модели подтверждён **только для данного вызова**. Generated tests/target-runtime gate не аттестованы, `release=BLOCKED`, NF-native `model_calls_authorized=0`. |
| Автономное продолжение external repair, решение 2026-12-05 | **USER_DIRECTIVE:** выполнять последовательные Claude implementer → независимый Codex reviewer исправления без запросов промежуточного approve; пользователя привлекать к финальному принятию, пересмотру архитектуры/лимитов или глобальным решениям. **Подготовлен, но НЕ запущен на Windows** локальный `NW-Autonomous-Repair.py`, SHA256 `8a3d2273a9584854bcf1851d8735972d6c4b124fc5ee7e57392f3230c60cec55`: default read-only, one-time `--run` до **3 Claude + 3 Codex calls**, Claude `--max-turns 15`, `--max-budget-usd 3`/раунд, суммарный CLI-estimated soft cap $9 (не billed guarantee и не включает неизвестную стоимость Codex). Вход — проверенный FAIL review `7eb2a3fe997143dfbf916ca1f23c335b` существующего run `20261204T183722`; строго 2 allowed Python files; trusted source inspector + AST, full-worktree inventory, immutable per-call ledger, no automatic model retry on unknown outcome, no generated test execution on unattested Windows sandbox. 1 pure selftest PASS, **5/5 simulated-provider offline E2E PASS**, no real Windows execution/evidence. Останавливается на advisory PASS (финальная приёмка отдельно), >3 rounds, provider error or scope/security drift; **no push/merge/release/NF-native calls**. Код передан пользователю как проверенный downloadable local artifact и сохранён как source в **Draft [PR #365](https://github.com/Sinev-Maksim/NoemaForge/pull/365)**, branch `nw/windows-autonomous-repair-20261205` поверх `8331186`, HEAD `4ec142180359ff7ed5b86482afc27ead80c40e48`; GitHub read-back обоих файлов совпал с исходным содержимым. PR не merged, нет Windows live evidence. |
| Autonomous repair actual Windows run 2026-12-05 | **VERIFIED_OPERATOR_OUTPUT:** пользователь запустил `NW-Autonomous-Repair.py --run` после прежнего независимого advisory FAIL review `7eb2a3fe...`, входной SHA256 review `5929cf5f9ae5adfebac129707c4562c0527fa1020b46981c9846f182c775f97c`. **Реально прошли 3 последовательных Claude implementer calls и 3 независимых Codex review**, каждая CLI стадия дошла до `CLAUDE_RESULT_VERIFIED`, `CLAUDE_PATCH_STATIC_VERIFIED`, `CODEX_EXITED`, `CODEX_REVIEW_ATTESTED`. После третьего review: **`STATUS=MAX_ROUNDS_REACHED`** и остановка без автоматических дополнительных трат; отдельная локальная immutable evidence session `auto-repair-9d4d7c89a2b4481b960b6b77b565a8c0`. По control flow контроллера отсутствие раннего `CANDIDATE_ADVISORY_PASS_TESTS_NOT_EXECUTED` означает, что все три advisory verdict остаются FAIL; содержание конкретных замечаний и реальные Claude cost hashes из state.json ещё не просмотрены. Настоящие generated tests НЕ выполнялись, no commit/push/merge/release; нельзя снимать NF-native gates. **Новый глобальный owner decision о дополнительном budget/scope нужен перед следующим model call.** |
| Итог read-only triage 2026-12-05 | **VERIFIED_OPERATOR_OUTPUT:** все три reviewer verdict SHA256 совпали: round1 `50f8b5d2c253a0435cc3dd6ede48c1c6dd6903ddebe993212f4e582389672d8d` (**6 блокеров**), round2 `56e0de3423f955fa9d22d50040728fb4db958469f4c01853ef06e6f81acffee2` (**5**), round3 `79652cbe7f5e71224a20513d8dfff74a0f9c292ac7598c6b25ed03e484b09b47` (**4**). Контроллер: `FINAL_STATUS=MAX_ROUNDS_REACHED`, `FINAL_REVIEW_CHAIN=VERIFIED_3_OF_3`, 3 Claude + 3 Codex, Claude CLI-estimated total **$3.7982386**, `GENERATED_TESTS_EXECUTED=false`. Последний FAIL: B1 конкурентное владение pipe handle / stop()-accept(); B2 валидация error/blockers не привязана к исходному action/stream_id; B3 `int` и oversized authkey требуют проверки до затратной конвертации/копирования; B4 JSON decoder допускает exponent overflow → nonfinite и несогласованную глубину. Нужен **новый глобальный owner budget decision**, предложение +2 Claude/Codex раунда при client-estimated $3/Claude round и неизвестной стоимости Codex; до авторизации только read-only/design. Разработан и сохранён подробный sanitize change pack в **Draft PR #365** `noemaforge/docs/reference/NW_WINDOWS_IPC_REPAIR_HANDOFF_20261205.md`, commit `dc0f3cb609c0314f53c165f559c4d661e0745dcc`, GitHub read-back PASS. |
| Разрешённое продолжение Windows IPC, 2026-12-05 | **USER_EXPLICIT_AUTHORIZATION:** из подтверждённого `MAX_ROUNDS_REACHED` сессии `auto-repair-9d4d7c89a2b4481b960b6b77b565a8c0`, round 3 review SHA `79652cbe7f5e71224a20513d8dfff74a0f9c292ac7598c6b25ed03e484b09b47` — максимум **2 дополнительных** последовательных Claude → Codex раунда, Claude CLI-estimated **$3/раунд, $6 новый общий лимит**, Codex `gpt-6.2-astra` `xhigh`, денежная стоимость Codex не подтверждена; **без промежуточного approve** до final/global decisions. Без новых разрешённых файлов, untrusted tests, push/merge/release. Создан единый Python `NW-Continue-Repair.py` (sha256 `fefeafe85f641b6887f1b06b9970c3208df87e2faf04d52b8c09671dc0c3b51b`) с точной проверкой всех трёх прежних ledger/manifests/reviews, source hashes/current inventory, single-use permanent authorization claim, отдельной private session и atomic per-call state, предыдущие artifacts read-only. Новый Codex review обязан явно B1–B4 и `GLOBAL_DECISION: REQUIRED/NOT_REQUIRED`; при REQUIRED автоматическая остановка. `py_compile` PASS, `--selftest` PASS, **17/17 simulated-provider E2E PASS**. На Windows и с реальными моделями этот controller **ЕЩЁ НЕ ЗАПУЩЕН**. Файл и offline test предоставляются как проверенные sandbox artifacts, **но source этих файлов ещё НЕ сохранён в GitHub**; решение/спецификация в Draft [PR #365](https://github.com/Sinev-Maksim/NoemaForge/pull/365) handoff commit `4ce701d7a7761d95b35feea8509c0b39617ba04b`, readback PASS. NF-native `model_calls_authorized=0`, `release=BLOCKED` без изменений. |
| Протокол защиты от повторов, решение 2026-12-05 | По запросу владельца восстановлено прежнее обсуждение NW self-heal v2.2 (14.08.2026): `stagnation_limit_per_task=4` для **одной стабильной failing task**, `traversal_depth_limit=0` и `global_iteration_limit=0` означали отсутствие глобального ограничения; `POST_FIX_SAME_TASK=true` не сбрасывал счётчик без реального прогресса; stable task = failed gate + stable failing test/review IDs; fingerprint patch/candidate+evidence. **Число 3 в историческом v2.2 как глобальный cap не подтверждено**: новая директива пользователя — checkpoint через каждые **3 завершённых Claude+Codex repair раунда** (3/6/9/...) для оценки реального продвижения, а не stop по достижении 3. Подготовлен single-file `NW-Continue-Repair-v2.py` SHA256 `8bf5072b52e921874bf24ffc0417a2aee59c56b1965b887bf8362d250029af3d` и offline tests SHA256 `1b5caabe4882f4524ce97639fc962ba28b03d2afdd8806105cb784c14b6c7f62`; `39/39` offline tests PASS, selftest PASS, compile PASS, **Windows NOT RUN**, no new models. Встроен deterministic gate до четвёртого раунда на предыдущем **6→5→4** blockers и уникальных source/review SHA, generic 6/9, detection cycles/review replay/churn/no progress/stable task 4; не выдаёт provider allowance. **Текущий отдельный owner budget остаётся +2 Claude+Codex и $6 estimated cap**, автоматически не становится безлимитным. Подробный документ `noemaforge/docs/reference/NW_PROGRESS_CHECKPOINT_PROTOCOL_20261205.md` в Draft [PR #365](https://github.com/Sinev-Maksim/NoemaForge/pull/365) commit `40091dcec3954653c778563bc0de0d0607f1d6a0`, readback PASS. Программные артефакты только в чате (**NOT_PERSISTED как GH source**), исторический source v2.2 в текущем repo не открыт, сведения из прошлых обсуждений. `release=BLOCKED` и NF-native model calls 0. |
| Навык и CI | Draft [#363](https://github.com/Sinev-Maksim/NoemaForge/pull/363) — `claude-codex-execution` и доказательная история; Premerge `47436033509` на `8331186` **FAIL overall** (известный Admin GUI route-inventory `/api/aat/run-all-pipelines`, #362), хотя Windows и UAT jobs SUCCESS. |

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

### 2026-12-05 — Follow-up owner console, ручное восстановление не завершено

**VERIFIED_OPERATOR_OUTPUT:** пользователь на clean diagnostic runner SHA `8331186ec118b44503cee1d030efb288e920cf44` проверил сохранённый Claude worktree `20261204T183722` через `windows_native_partial_recovery.py`. Статус `PARTIAL_CODE_PRESERVED`, ровно два файла, source SHA `899b5dfc55f1911aa4a8094db9cff6f5e60fce54`, fingerprint SHA256 `dd2909b7149257cbc894d541097648c4a63bc189dd7d06b1a149f579e7145fa5` (source) и `31737d1973bf6f3276660bef98d7782d5b88b28c8a8afe94f5a20beba781e502` (test), `READY_FOR_NEW_INDEPENDENT_REVIEW`. Generated tests по-прежнему НЕ выполнены.

Следующий ввод `codex` сообщил `Disconnected from this task. Any running work continues`; liveness/ownership UNKNOWN. В модели `Read-Host` случайно оказался фрагмент PowerShell `tate = [ordered]@{`, вызвав `INVALID_MODEL_ID`. `REVIEW` не был введён, сработал `REVIEW_NOT_AUTHORIZED`. Далее последовательная вставка некорректно создала `$state`, вызвав ParserError и последующие missing-property ошибки. При этом прямой `codex exec --sandbox read-only --model $CodexModel` **был послан оболочке**; numeric exit, actual provider delivery/billing и review verdict UNKNOWN. Новый отдельный каталог артефактов `codex-review-attempt-999d8ef3e9e64c329623f669fbf4185c` существует по выводу, но содержимое ещё не классифицировано. Пустые `REVIEW_STATUS=` / `CODEX_EXIT=` не означают PASS. Исходная старая Codex попытка и partial Claude worktree должны сохраняться.

Пользователь назвал предпочтение **GPT-6.2 Astra xhigh**; ожидаемые аргументы CLI `--model gpt-6.2-astra -c 'model_reasoning_effort="xhigh"'`. Это **PROPOSED_SELECTION**, не `model_access_confirmed`. Далее: локально проверить Codex task/process liveness и существующий новый attempt directory, использовать цельный PowerShell `.ps1` с default read-only, новой unique attempt записью и отдельным явным approval, не повторять старый цикл, не исполнять generated tests на непротестированной изоляции. `REVIEW_BLOCKED`, `model_calls_authorized=0`, `release=BLOCKED` неизменны. Источник: прямой операторский транскрипт, без копирования сырых private CLI логов в GitHub.

### 2026-12-04 — Windows-native Claude/Codex: дополнительный подтверждённый операторский контур

Это **отдельная внешняя developer CLI lane**, не продолжение оплаченного NWEV21 native runtime; `model_calls_authorized=0` в NWEV21 остаётся неизменным. Полная история прежних попыток и исправлений с provenance содержится в `noemaforge/docs/reference/CLAUDE_CODEX_EXECUTION_EVIDENCE.md` из Draft PR [#363](https://github.com/Sinev-Maksim/NoemaForge/pull/363). Навык опубликован как две зеркальные копии `.agents/skills/claude-codex-execution/SKILL.md` и `.claude/skills/claude-codex-execution/SKILL.md` (в draft, не merged). Более ранние июнь/июль/ноябрьские записи из чатов — `HISTORICAL_CHAT_*`, а не новая runtime-аттестация.

- **Windows IPC:** исходный `AF_UNIX` в Python пользователя недоступен; `AF_PIPE` smoke 8/8 был подтверждён пользователем при `d5d36b7348e59b701e7bb37d317dcded28fc0afb` (#357). Это не доказывает ACL/peer identity, epoch/lease/sandbox или privileged ToolProxy.
- **Harness:** исправлены PowerShell 5.1 informational stderr/exit handling, некорректный Claude JSON `subtype=success`+`is_error=true`, перенос длинных JSON-строк, ошибочная проверка `--max-turns` через help, повторявшееся тело скрипта. Первый Claude run `20261204T124314` имел подтверждённое `OAuth session expired and could not be refreshed`, ноль изменённых файлов и не был повторён.
- **Claude partial:** операторский run `20261204T183722` на source SHA `899b5dfc55f1911aa4a8094db9cff6f5e60fce54` дошёл до `error_max_turns` (11 turns, API 304195 ms, USD 1.383748 по CLI) с 2 файлами и `DIRTY_PRESERVE`. Рабочий tree — локальный; в публичный GitHub эти два файла ещё не перенесены/не аттестованы.
- **Codex review:** существующий `Invoke-NW-Windows-PartialRecovery.ps1 -Review` зарегистрировал одну попытку и `CODEX_PARTIAL_REVIEW_FAILED`, но не verdict. Пользователь затем выполнил **только** read-only `windows_native_codex_failure.py --run-id 20261204T183722 --show-model-id` после успешных fetch/SHA check/detached checkout на `8331186ec118b44503cee1d030efb288e920cf44`. Вывод: `MODEL_NOT_FOUND`, `failed_review_logged_model_id=gpt-5.5` (`CODEX_LOCAL_LOG_HEADER`), `user_codex_config_model_id=gpt-5.5`, 2524 байта/47 строк, `ONE_ATTEMPT_RECORDED`, `review_file_state=MISSING`, `review_file_verdict=NOT_ATTESTED`, `REVIEW_BLOCKED`; `codex_process_exit_code=null`, `original_cli_exit_code_available=false`, `model_access_confirmed=false`, `source_changed_by_diagnostic=false`, `review_authorized_by_diagnostic=false`.
- **Полная хронология из первичного транскрипта (передан пользователем 2026-12-05, 257 строк):** после интерактивного `claude auth login` оператор выполнил ещё один успешный `claude auth login` и `claude auth status --text` (Claude Pro, активная тогда авторизация; не доказывает model entitlement). Перед каждым этапом подтверждались clean diagnostic checkout, `fetch`, равенство `FETCH_HEAD` с заданным SHA и `checkout --detach`: `899b5df` (вызов Claude с `-ReviewRounds 2 -ClaudeMaxTurns 10 -ClaudeMaxUsdPerRound 3`; фактически 1 Claude attempt и 0 Codex), `56ca746` (первая и единственная Codex `-Review` попытка, `GENERATED_CODE_NOT_EXECUTED`, затем fail), `9fb564d` (read-only `MODEL_NOT_FOUND`), `8331186` (read-only `--show-model-id`, `gpt-5.5`). `ClaudeMaxTurns=10`, а `claude_num_turns=11` — наблюдаемое расхождение счётчиков, не доказанное нарушение ограничителя. Clean diagnostic checkout и отдельный `DIRTY_PRESERVE` Claude worktree не путать. В предоставленном журнале присутствуют OAuth URL/account-identifying fields — в публичный GitHub **не копировать** их значения. Повторный login после подтверждённого успеха не нужен.
- **Текущий фикс:** #361 @ `8331186` — `-CodexModel` обязателен для *будущего* `-Review` и передаётся как `--model`; синтаксис модели не подтверждает права аккаунта. Имеющаяся review-attempt guard не позволяет слепо повторить одну и ту же попытку, даже после исправления выбора модели. Следующее действие: в интерактивном Codex `/model` посмотреть реально доступные account модели **без paid review**, затем отдельно согласовать новую уникально учитываемую reviewer попытку/предварительно review-only механизм; старую историю и хеши сохранить.
- **CI:** exact `8331186`, run `47436033509` FAIL overall: Windows-native job `145401302259` SUCCESS, UAT `145401301893` SUCCESS, quality job `145401754428` FAIL по `/api/aat/run-all-pipelines` (issue #362). Не снимать release/review gates.
- **Ветвление:** Draft #361 stacked на #357; Draft #363 stacked на #361, его HEAD на момент сверки расходится с latest #361 (18 commits ahead / 25 behind). Не делать auto-rebase/merge. Ветка `codex/**` может инициировать self-hosted Codex workflow по GitHub Actions; обновления контекста не должны неявно вызвать провайдер.

**Статус:** `VERIFIED_OPERATOR_OUTPUT` для предыдущего реального внешнего Windows loop **3 Claude + 3 Codex, MAX_ROUNDS_REACHED**, независимый read-only triage 3 FAIL-review 6→5→4; **разрешён +2+2 внешний budget**, новая checkpoint-защита **3/6/9...** и стабильная failing task stagnation **4** добавлены в локальный `NW-Continue-Repair-v2.py`, 39/39 mocked offline tests PASS. **НОВАЯ Windows execution ещё не началась**, real model calls нового цикла 0, авторизационный лимит не расширен. Source локального нового controller — chat artifact, не GitHub source; documented protocol в Draft PR #365, проверено. External lane `READY_FOR_ONE_OWNER_LOCAL_CONTINUATION_WITH_PROGRESS_GATE` (не `PASS`); NF-native gates `BLOCKED`; `release=BLOCKED`. Не делать повторный Claude/Codex call, не выполнять Windows generated tests в непривилегированно незащищённой среде и не выдавать эту lane за NF-native acceptance.

## 7. Текущие задачи, блокеры и следующий безопасный шаг

### NWEV-INFRA-01 (идёт)

Read-only contract/review probe `NWEV21_INFRA01_Probe.py` (v0.1) подготовлен, в отдельной среде **9/9 offline-тестов PASS**, но **Windows-выполнение пользователем ещё не подтверждено**. Probe читает existing run, сверяет manifest/parent/frozen tests, вызывает sealed Night Watch router с **ненаблюдаемым набором провайдеров** и строит два preview-документа (`EvolutionWorkItem`, `EvolutionReleaseGateResult`) по схемам из выбранного NF SHA. Preview не сохраняются как фактический runtime event и не являются полным NF-native acceptance.

Ожидаемо: `ok=true` и **`review_gate_pass=false`**, `coderabbit_required=true`, `native_runtime_connected=false`, `release=BLOCKED`. Положительный статус этого probe не открывает модельные вызовы.

Для завершения INFRA-01 потребуются: настоящий ToolProxy/epoch-bound capability, общий exclusive resource lease, production-relevant reviewer/CodeRabbit evidence, полноценная схема Evolution events с trust provenance, изоляция тестового runner, crash/reboot recovery и отдельный independent architecture review.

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
4. Для следующего шага запросить/проанализировать результат запуска `NWEV21_INFRA01_Probe.py` **в существующем NWEV21**, не повторяя prepare.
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
| 2026-12-05 | Усилена новая 3-round progress gate защита: **немедленный** anti-replay после каждого review (повторный review SHA или цикл composite source SHA), **немедленная** проверка 4 подряд застойных попыток stable failing task, независимо от границы тройки. Full checkpoint через 3/6/9 остаётся и проверяет убывание stable B1–B4 IDs/блокеров и отсутствие новых падений. Версия `NW-Continue-Repair-v2.py` SHA256 `8bf5072b52e921874bf24ffc0417a2aee59c56b1965b887bf8362d250029af3d`; offline tests SHA256 `1b5caabe4882f4524ce97639fc962ba28b03d2afdd8806105cb784c14b6c7f62`. | `39/39` offline mock-E2E PASS, py_compile/selftest PASS, **Windows NOT RUN**, no new models. Protocol doc in draft PR #365 @ commit `40091dcec3954653c778563bc0de0d0607f1d6a0` readback PASS. Source/test scripts not GH-persisted; user-visible sandbox artifacts exist. Old 2+2 external call budget still unchanged; `release=BLOCKED`. |
| 2026-12-05 | Владелец уточнил правило **3 — не абсолютный предел раундов, а защита от циклических повторов**: каждые последующие 3 делать evidence checkpoint. Сопоставлено с восстановленным Night Watch v2.2 протоколом 14.08.2026: 4 попытки на одну стабильную застрявшую задачу, global iteration=0, traversal depth=0, fingerprint gate/review/test, POST_FIX SAME_TASK не сбрасывает stagnation. Сделан и проверен `NW-Continue-Repair-v2.py` с checkpoint на 3/6/9 и отдельными прежними 2+2 budget gates; при 6→5→4 review blockers и уникальных source/review hashes возвращает `PROGRESS_EVIDENCED_NOT_ACCEPTED` (промежуточный progress, не acceptance). | SHA256 `8bf5072b52e921874bf24ffc0417a2aee59c56b1965b887bf8362d250029af3d`, тесты `1b5caabe4882f4524ce97639fc962ba28b03d2afdd8806105cb784c14b6c7f62`, py_compile/selftest/39/39 fake-provider scenarios PASS, **NOT YET WINDOWS-RUN**, 0 новых вызовов моделей. Документ протокола `NW_PROGRESS_CHECKPOINT_PROTOCOL_20261205.md` GitHub Draft PR #365 @ `40091dc` verified; новый код и тесты **NOT_PERSISTED в GH**, только sandbox artifact. `release=BLOCKED`, NF-native model calls 0. |
| 2026-12-05 | Явное разрешение владельца: **+2 последовательных Claude+Codex Windows external repair rounds** без промежуточных запросов, Claude $3/round / $6 new estimated cap, Codex `gpt-6.2-astra` `xhigh` с неизвестной денежной стоимостью; строго два уже разрешённых файла, без generated test execution, merge, release. Подготовлен `NW-Continue-Repair.py`: проверка predecessor `VERIFIED_3_OF_3` (state, review SHA, file SHA, full worktree manifests), restart fail-closed, single-use permanent budget claim, B1–B4 и global-decision reviewer gate. | `SHA256=fefeafe85f641b6887f1b06b9970c3208df87e2faf04d52b8c09671dc0c3b51b`, `py_compile` PASS, `--selftest` PASS, **17/17 offline fake-provider E2E PASS**, ни одного нового CLI/cloud call, **NOT YET WINDOWS-RUN**. Source artifact только в чате, исходники/тесты controller ещё не GitHub-persisted (не притворяться). Decision/handoff в Draft PR #365 commit `4ce701d`, readback PASS. `release=BLOCKED`; NF-native model calls 0. |
| 2026-12-05 | Оператор предоставил полный результат read-only triage завершённого Windows autonomous repair: **FINAL_REVIEW_CHAIN=VERIFIED_3_OF_3**, итог 6→5→4 конкретных review blockers, **$3.7982386** оценочных Claude затрат, 3/3 Claude и 3/3 Codex, тесты не выполнялись, release BLOCKED. Round-3 SHA256 `79652cbe7f5e71224a20513d8dfff74a0f9c292ac7598c6b25ed03e484b09b47`. Четыре дефекта сосредоточены в pipe lifecycle, typed deny validation, preflight resource caps, JSON decoder symmetry. | Результат VERIFIED_OPERATOR_OUTPUT (privately supplied local report); прямое чтение локального source-кода с раунда 3 невозможно через GitHub, поэтому утверждать fixes / native PASS нельзя. Предложен bounded 2+2 continuation только после нового глобального разрешения; change pack сохранён в Draft PR #365 @ `dc0f3cb`, readback verified. Предыдущий 3+3 бюджет потреблён; `STOPPED_OWNER_GLOBAL_DECISION_REQUIRED`, `release=BLOCKED`, `NF native model calls 0`. |
| 2026-12-05 | **Реальный автономный Windows цикл выполнен**, source `899b5df`, input review SHA256 `5929cf5f...`: три раунда `CLAUDE_RESULT_VERIFIED` → `CLAUDE_PATCH_STATIC_VERIFIED` → `CODEX_REVIEW_ATTESTED`; контроллер остановился `MAX_ROUNDS_REACHED`, session `auto-repair-9d4d7c89a2b4481b960b6b77b565a8c0`. Новых циклов без решения владельца не выполнять. | `VERIFIED_OPERATOR_OUTPUT` из консоли (не mock); три результата review подтверждены стадиями, ни одного PASS по control flow; локальные verdict texts и реальные SHA после раундов ещё не извлечены. Prepared read-only helper `NW-Repair-Triage.py` (SHA256 `1da538de5b8028dbedb18a2cdfe21cb49fa64f8b1401a4d2fab48f2655fe05f3`), py_compile PASS, one positive and one tampered-evidence offline fixture PASS, **не исполнен на Windows**. `release=BLOCKED`, NF-native model calls 0. |
| 2026-12-05 | Создан новый **Draft PR #365** для воспроизводимого bounded autonomous Windows external repair: `noemaforge/tools/windows_native_autonomous_repair.py` и `noemaforge/tests/test_windows_native_autonomous_repair_controller.py` на `nw/windows-autonomous-repair-20261205`, исходный base `8331186`, HEAD `4ec142180359ff7ed5b86482afc27ead80c40e48`. Полный скрипт повторно проверен на соответствие chat artifact; тесты адаптированы к репозиторной структуре. | GitHub read-back content совпал для 2/2 файлов, `python -m py_compile` PASS, офлайновый selftest PASS, fake-provider E2E 5/5 PASS в repo layout. **NOT WINDOWS LIVE**, **NO PROVIDER CALLS**, no CI/target acceptance yet, no merge. Owner's one-time local `--run` разрешает bounded external CLI cycle; native NF A3–A7 остаются BLOCKED. |
| 2026-12-05 | Новое прямое требование владельца: **автономная доработка без вмешательств до final/global decisions**. Создан локальный Python-controller для существующего FAIL review `7eb2a3fe...`: 3 последовательных Claude+Codex раунда, no inter-round prompts, изменять только 2 Windows IPC-файла, fail-closed ledger/bounds, no native tests/merge/release. | SHA256 `8a3d2273a9584854bcf1851d8735972d6c4b124fc5ee7e57392f3230c60cec55`; `python -m py_compile` PASS; builtin offline selftest PASS; 5/5 fake-provider E2E PASS (PASS/FAIL loop/out-of-scope/no-diff/inspect), **NOT EXECUTED on Windows**, **NO NEW REAL PROVIDER CALLS**. Потом source + offline fake-provider E2E tests сохранены в **Draft PR #365** (`nw/windows-autonomous-repair-20261205` @ `4ec142180359ff7ed5b86482afc27ead80c40e48`), GitHub read-back обоих файлов PASS; чат-артефакт доступен пользователю. Нет merge/real Windows run. Только явный локальный `--run` разрешает до 3+3 внешних вызовов в этом scoped lab, NF-native авторизация не меняется. |
| 2026-12-05 | **Новый внешне авторизованный независимый Codex review завершился**: source `899b5df`, run `20261204T183722`, v2 script с двумя явными approvals, `gpt-6.2-astra` / `xhigh`, `CODEX_EXIT=0`, `ADVISORY_FAIL_BLOCKERS_REMAIN`, отдельный evidence attempt `7eb2a3fe997143dfbf916ca1f23c335b`. Предыдущие логи и исходники сохранены. | `VERIFIED_OPERATOR_OUTPUT`; `verdict.md` и конкретные blocker findings **ещё не получены**. Успех CLI/model access не означает PASS review. No retry until findings; NF native calls 0; `release=BLOCKED`. |
| 2026-12-05 | После предыдущего Agent Command Center `Working=0/Inactive=12` пользователь запустил `codex agents`; автообновление Codex CLI с `0.167.1` до `0.174.0` успешно установлено, установщик потребовал restart Codex, второй `codex agents` не вывел состояния. Выполнены `Unblock-File` и локальный `NW-Resume-Codex-Review-v2.ps1` по умолчанию: `PARTIAL_CODE_PRESERVED` (2 файла/fixed SHA256/AST PASS), прежняя manual review attempt `999d8ef3...` с 1599 B log, missing state/verdict и `MODEL_NOT_FOUND`; новые Codex PID `239588,240420`; `INSPECT_ONLY_COMPLETE; NO_MODEL_CALLS`. | Прямой операторский PowerShell вывод. Смена PID соответствует обновлению, не доказывает текущую task liveness. Нужен свежий `Working 0` в CLI после restart перед операторским `-ConfirmedAgentsInactive` и отдельным one-call review approval. `REVIEW_BLOCKED`, `model_calls_authorized=0`, `release=BLOCKED` сохраняются. |
| 2026-12-05 | Пользователь открыл Codex Agent Command Center (Codex CLI v0.174.0): **All 12, Needs you 0, Working 0, Ready 0, Inactive 12**, включая два прежних reviewer task из `~\.noemaforge\nwev21_nf_source_ab12cb61` (Inactive 1h и 7h). TUI отображает `GPT-6.2-Astra default`, что подтверждает наличие выбора в UI, но не успех отдельного `codex exec --model`. | `VERIFIED_OPERATOR_OUTPUT`; прежний `CONCURRENT_CODEX_TASK_POSSIBLE` — избыточный preflight по наличию любых `codex.exe`, а не подтверждённая working task. Предлагается reviewed stand-alone `NW-Resume-Codex-Review-v2.ps1`: inspect-only default; для review при фоновых процессах — `-ConfirmedAgentsInactive`, повторное ручное подтверждение `ALL_CODEX_TASKS_INACTIVE`, затем отдельное `AUTHORIZE_ONE_CODEX_REVIEW`, новый неизменяемый attempt ID, сохранение SHA256 и FAIL-CLOSED. Скрипт не выполнялся на Windows и не является NF-native одобрением. `REVIEW_BLOCKED`, `model_calls_authorized=0`, `release=BLOCKED` сохраняются. |
| 2026-12-05 | Windows CPU/handle follow-up для двух `codex.exe` без родительского процесса и без детей: PID `223828` CPU `5.22 -> 5.23` с, handles `400 -> 400`; PID `226472` CPU `13.94 -> 14.31` с, handles `227 -> 227` за 5 секунд. Ненулевая активность второго процесса, **не доказательство выполняемой агентной задачи**, равно как отсутствие детей не доказывает idle. | VERIFIED_OPERATOR_OUTPUT пользователя. Подтверждена документированная команда `codex agents` для проверки TUI task status; ранее Codex выдал resume ID `01a243c9-aacc-7741-9a09-f7ceba394228`. Не делать `Stop-Process -Force`, не обходить current process gate; если задач нет, проверять ложноположительный background-daemon gate отдельно. `REVIEW_BLOCKED`, `model_calls_authorized=0`, `release=BLOCKED`. |
| 2026-12-05 | Windows CIM tree follow-up: `codex.exe` PID `223828` (started `01:20:13`) and PID `226472` (`01:20:14`) each have `Children=0`, share parent PID `220616`; parent itself was absent in process enumeration. Indicates possible orphaned/linked Codex instances; no proof that an active task stopped. | New VERIFIED_OPERATOR_OUTPUT. Local review script conservatively blocks any `codex` process. Proposed read-only two-snapshot CPU/handles check, then inspect agent task and close gracefully if no active work; do not bypass gate/force kill. `REVIEW_BLOCKED`, `model_calls_authorized=0`, `release=BLOCKED`. |
| 2026-12-05 | Follow-up Windows Process CIM: оба обнаруженных `codex` PID `223828` и `226472` имеют общего родителя PID `220616` и моменты запуска `2026-12-05 01:20:13` и `01:20:14`; команда дала `INTERACTIVE_OR_OTHER` для обоих, потому что нет совпадения args `exec`/`resume`, а не потому что они заведомо idle. | `VERIFIED_OPERATOR_OUTPUT` пользователя; текущий локальный recovery script гейтирует по **любому** процессу с именем `codex`, поэтому новый `-Review` по-прежнему преднамеренно `CONCURRENT_CODEX_TASK_POSSIBLE`. Не выполнять force kill/bypass. Следующее: read-only CIM inspection parent/child/name/start и штатное закрытие только после определения активности. `REVIEW_BLOCKED`, `model_calls_authorized=0`, `release=BLOCKED`. |
| 2026-12-05 | Пользователь применил `Unblock-File`; локальный `NW-Resume-Codex-Review.ps1` дважды завершил inspection-only: `PARTIAL_CODE_PRESERVED` (2 файла, ожидаемые SHA256, AST PASS), прошлый manual attempt `999d8ef3...` имеет log 1599 B, `state=False`, `verdict_file=False`, `MODEL_NOT_FOUND`. Обнаружены два Codex PID `223828,226472`; явный `-Review -Model gpt-6.2-astra -Effort xhigh` остановился на `CONCURRENT_CODEX_TASK_POSSIBLE` **до нового model call**. | Новый verified operator console output. В скрипте `Get-Process -Name codex` — консервативная защита по наличию процесса, не доказательство активной задачи. Следующий шаг: read-only CIM inspection PID/PPID/start/type и проверка состояния задачи в Codex UI, штатное завершение лишь после подтверждения. `REVIEW_BLOCKED`, `model_calls_authorized=0`, `release=BLOCKED` сохраняются. |
| 2026-12-05 | Новый Windows operator blocker: запуск сохранённого `Downloads\NW-Resume-Codex-Review.ps1` через `& $script` завершился `UnauthorizedAccess` / файл не подписан согласно PowerShell Execution Policy **до исполнения команд скрипта**. Это локальная настройка Windows/MOTW, не ошибка Codex, Claude или NF; diagnostic review не стартовал в этом запросе. | Предложено read-only `Get-ExecutionPolicy -List`, `Get-AuthenticodeSignature`, точечное `Unblock-File -LiteralPath $script` для доверенного скачанного файла, затем inspection-only `& $script`; централизованную AllSigned policy не обходить. `REVIEW_BLOCKED`, `model_calls_authorized=0`, `release=BLOCKED` сохраняются. |
| 2026-12-05 | Проверен второй PowerShell transcript: сохранённые Claude code/test SHA256 PASS; неуспешная ручная последовательность проверки с `INVALID_MODEL_ID`, отсутствующим approval, сломанным `$state` и неизвестным outcome возможного нового Codex exec. Навык исправлен на передачу цельного `.ps1` с fail-closed. | `VERIFIED_OPERATOR_OUTPUT` нового transcript; дополнительная модель не запускалась этим GitHub-обновлением; `REVIEW_BLOCKED`, `release=BLOCKED`. |
| 2026-12-05 | Уточнена подтверждённая chronology по полному 257-строчному PowerShell transcript: двойной успешный OAuth login, 4 source pins/checkout, реальные Claude args, один Codex review attempt, две read-only диагностики; приватные значения исключены. | `VERIFIED_OPERATOR_OUTPUT` пользователя; журнал навыка в draft #363; не было нового model call/review, статус `REVIEW_BLOCKED`, `release=BLOCKED`. |
| 2026-12-04 | Восстановлены предыдущие Claude/Codex консольные попытки, фикс `8331186`, Windows partial run `20261204T183722` и точный сохранённый Codex `MODEL_NOT_FOUND` без review verdict. Review/CI/release остаются BLOCKED. | Новый verified operator JSON `--show-model-id`, исходные GitHub SHA/PR #357/#361/#363, CI `47436033509`; без новых моделей, без публикации кода, без автоматического merge. |
| 2026-11-23 | NWCTX-SMOKE-20261123-01: WRITE/UPDATE persistence smoke test; защита от устаревшей версии PASS. | Первый write commit `81c0bb255bf7a6459a312ff668e3bcb08fb81217` подтверждён read-back (blob `30394c09a73cb831d0c70a181c4c82d5d7b4c678`). Повторная запись с устаревшим blob `9cd962a6a18109769d88fb68ad81a1140785784e` отклонена GitHub HTTP 409, состояние осталось неизменным. Второе обновление — этот commit; резервный Project-снимок требует обновления отдельно. |
| 2026-11-23 | Уточнено назначение: межчатовый хранитель контекста ChatGPT Project «ОС_ИИ», а не только GitHub-файл. Добавлен протокол start-of-chat/end-of-turn, Source of Truth, Project Instructions и контроль drift снимков. | Прямое решение пользователя; на момент первоначальной проверки Project-файл не был обнаружен; позднее подтверждена его доступность. |
| 2026-11-23 | Инициализирован единый `NW_CONTEXT.md`. Сведены Native NW, NF contracts, DEV-001..011, v2 NO-GO, NWEV21 run и INFRA-01. | Пользователь явно потребовал вести файл; исходники и выводы перечислены выше. |

---
**Контроль перед любыми следующими действиями:** реальный run `NWEV21-20261123T130839Z-2100f6c96` остаётся `PREPARED_INTEGRATION_BLOCKED`; `model_calls_authorized=0`; `release=BLOCKED`. Это не ошибка, а корректное состояние безопасности.
