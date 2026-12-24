# 1ma Cloud, block 2: sign-in and an own 1ma for every employee

22.12.2026. Status: revision 2, after the one GPT Astra review (12 findings). Waits
for the owner's «ок» on «Приёмка». No code before it.
Risk paths: login and permissions, personal data, data deletion, the release mechanism. Every package below touches one
of them, so every review runs at high reasoning.

## Приёмка

Что станет работать, как проверим, чем рискуем.

1. **Ответственный добавляет сотрудника, и тот сразу попадает в свой 1ma.** Ответственный открывает страницу Team,
   пишет имя, получает личную ссылку и отправляет её как удобно. Сотрудник открывает ссылку в браузере, нажимает
   одну кнопку и работает: свои чаты, файлы, задачи и боты. Ставить ничего не нужно, пароля нет. _Проверка:_ два
   сотрудника в двух разных браузерах; использованная ссылка второй раз не открывается.
2. **Каждый видит только своё.** Ни сотрудник, ни его агент не могут открыть чужие чаты, файлы и ключи. _Проверка:_
   сотрудник открывает адрес коллеги и видит экран входа; агент первого по прямой просьбе пытается достать файлы
   второго и ключ компании и не может.
3. **Модель подключается один раз на всю компанию.** Ответственный вводит ключ на той же странице, и он работает у
   всех. Нет своего ключа: подключаем наш, клиент его не видит. Вторым шагом подписки: компания покупает сотрудникам
   места у Claude или ChatGPT, и каждый один раз входит в своё место у себя в настройках (войти одному за всех нельзя,
   это запрещают правила обеих компаний). _Проверка:_ после ввода ключа оба сотрудника получают ответы, текст
   появляется по мере написания; самого ключа не видно ни на странице, ни в чатах.
4. **Потерял телефон или уволился: доступ закрывается сразу.** New link даёт новую ссылку и выключает все прежние
   ссылки и входы. Remove закрывает 1ma сотрудника и останавливает его ботов и задачи; через 30 дней чаты и файлы
   стираются с сервера и из наших копий. До этого человека можно вернуть той же кнопкой New link. _Проверка:_ у
   сотрудника открыта вкладка, нажимаем Remove, вкладка перестаёт работать; стирание проверяет автоматический тест.
5. **Поломки и обновления не бьют по людям.** За каждым 1ma следит тот же сторож, что и за ботами: упал — поднимается
   сам, не поднялся — вам уведомление. Обновление либо проходит у всех, либо все остаются на прежней версии. Копия
   каждую ночь. _Проверка:_ роняем 1ma одного сотрудника, у второго всё работает; выкатываем сломанную версию.

Сначала всё это проверяют автоматические тесты на временном сервере GitHub с ненастоящей моделью, вам покажу снимки
экранов. С настоящим сервером, ключом и подпиской вы проверите сами на общем тесте трёх частей.

**Чем рискуем.**

- Ссылка — это ключ от двери: кто первым открыл, тот и вошёл. Она работает один раз и 7 дней; если попала не туда,
  New link закрывает чужой вход. Но если чужой успел поработать внутри, он мог оставить там своё задание или бота:
  тогда правильно нажать Remove и разобрать вместе с нами.
- Ответственный технически может войти вместо сотрудника: сделать ему новую ссылку и открыть её самому. Сотрудника
  при этом выкинет. Поэтому мы не обещаем сотруднику, что это невозможно.
- После стирания на 30-й день данные ещё около недели лежат в запасной копии всего хранилища, потом исчезают и там.
- Если агент сотрудника прочитает вредную страницу, она может выманить доступ к 1ma этого сотрудника. До коллег и
  ключа компании она не доберётся.
- Все сотрудники компании живут на одном её сервере. Сколько памяти нужно на человека, ещё не измерено; измерим первым
  делом, от этого зависит размер и цена сервера.

**Что не входит:** роли и права; отчёт и лимит по каждому человеку (общий месячный лимит компании есть); вход через
Google и Microsoft; приложение на телефон (в браузере телефона работает); больше 15 человек; общие боты и общие чаты
внутри личного 1ma (это следующий блок, совместная работа); подключение почты, таблиц и CRM к личному 1ma (у общего
бота есть); агент сам ходит по сайтам в браузере; модель видит картинки; выбор из нескольких моделей; установка на
сервер клиента (отдельный шаг после общего теста).

## Owner's decisions (22.12.2026, verbatim)

- Order: «давай делаем сперва 1. Вход и свой 1ma у каждого сотрудника. 2. Совместную работу. 3. Анонимайзер, взяв за
  основу старый проект. тест отложим, пока не сделаем все 3».
- Sign-in: «личная ссылка. Только не понимаю зачем от бота? для этого нужен бот в тг?»
- Where: «Сначала на нашем сервере».
- Models: «я думаю нужно и ключ, и аодписки. Админ думаю клиента должен подключать попдиски и вводить ключи. Если у
  нх своего нету, то мы будем предлагать наши ключи.» Then: «и ключ и подписки делаем, но делай аккуратно по очереди,
  без спешки, с обязательным ревью. Твоя работа очень важна, потому что это enterprise функци, они не терпят косяков».
- The administrator and chats: «Без кнопки, как у них» (as in ChatGPT and Claude for companies).
- A person leaves: «Закрыть и стереть через 30 дней».
- Not included: «Да, всё это потом» (roles, per-person report and limit, Google/Microsoft sign-in, phone app, more
  than 15 people).
- Whole project: «главное не делай ничего лишнего, делай простои и эффективно»; «откуда ты взял все эти функции …?
  так делают конкуренты? Если да - делаем. Если нет - не усложняй».

Read by the coordinator, shown to the owner in point 3: "the administrator connects subscriptions" means the company
buys and assigns seats in the vendor's own admin console, and each employee signs in to their own seat. Neither vendor
allows one sign-in for several people, so no step for it exists on our Team page.

## What exists and what is copied

- bb 0.52, T3 Code and Orca share one model: a one-time link signs a browser in; no people, no roles; several people
  = one server per person. JupyterHub is the proven shape for that: one entrance, one server per person. We copy it.
- bb already has what a person needs: one-time code or `/pair#code=` link (10 minutes), HttpOnly cookie, sign-out
  after 30 days without use, device list and revoke. No password, no session system of our own for employees.
- Removal, 30 days, return on re-adding, no "read chats" button: as ChatGPT Business and Claude Team.
- One subscription for several people is forbidden by both vendors. An API key owned by the company for its own staff
  is allowed. An employee's own seat inside the vendor's unmodified program hosted for them is allowed; whether bb's
  sign-in panel around it is fine is open and blocks only the release of part G.
- Block 1 gives: one server per company, signed bundle, model gateway with a hard monthly limit, health and repair,
  nightly copies, releases with return to the old version, a pause that stops Telegram, routines and hooks together,
  the operator's `1ma cloud` commands.
- There is no live company yet, so nothing is migrated: this replaces parts of block 1 in place.

## Design

**A. A person's space.** One company server stays as it is, with `company.service` for the shared bots. Each person
gets on the same server: an OS user `1ma-p-<slug>` (uid 20000+n, never reused), a unit `1ma-person@<slug>` in its own
network namespace, a common slice with memory, CPU and task caps, a home `0700`. All homes live on a filesystem of
their own (one image file on the server's disk) with a limit per user: one person cannot fill the server, and the
staging folder for copies lies outside it and does not count against anybody. Everyone uses the same ports 38886/38896
inside their own namespace. Out: internet and DNS only; no other person, no host, no private network, no cloud
metadata. In: only `/run/1ma-door/<slug>.sock` (`systemd-socket-proxyd` inside the namespace, so bb sees a loopback
peer and keeps its cookie Secure). The model: a socket at 127.0.0.1:18443 inside the namespace to the gateway. No
containers: systemd gives the same walls with parts we already run. `<slug>` is 8 random characters, first a letter:
names would stay in public certificate logs.

**B. The root helper** `cloud/people/people.mjs`, one JSON line over `/run/1ma-people.sock` (only `1ma-entry`) and a
root command. It owns two files in `/var/lib/1ma-people`: `registry.json` (people: slug, n, name, state, dates; which
slug is the administrator) and `links.json` (SHA-256 of invites and of the Team session). **Both stay outside every
in-place return to an older copy**: a rollback or a recovery never brings a removed person or an old link back. A copy
carries the registry only for rebuilding a lost server.

| State                          | Server may run                             | Door open, link usable |
| ------------------------------ | ------------------------------------------ | ---------------------- |
| `adding`, `resetting`          | yes, privately, for the helper's own check | no                     |
| `active`                       | yes                                        | yes                    |
| `removed`, `erasing`, `erased` | no                                         | no                     |

The unit's start condition reads the left column, the door's the right one; both read the registry at every start. Boot
and repair start only `active`. A crash half-way through `adding` or `resetting` is finished by the same verb or by the
daily and boot `1ma-people-sweep`.

| Verb     | Needs              | Does                                                                                                                                                                                  |
| -------- | ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `redeem` | invite token       | person active, token unexpired and unused → mints bb's code on that person's server, spends the token, returns slug and code; for the administrator also a new Team session (30 days) |
| `list`   | Team session       | names, states; also the check before the entrance passes a new AI key on                                                                                                              |
| `add`    | Team session, name | creates the space, returns an invite token; refuses above 15 people or above the server's memory or disk                                                                              |
| `link`   | Team session, slug | ends every sign-in, returns a new token; on a removed person before day 30 also brings them back                                                                                      |
| `remove` | Team session, slug | see E; never the administrator                                                                                                                                                        |
| `admin`  | root only          | see "The administrator"                                                                                                                                                               |

A Team session belongs to one slug and counts only while that slug is the administrator and active. `add`, `link`,
`redeem` and `admin` answer "Updating, try again in a few minutes" while an update or a recovery runs; `remove` always
works at once. Nothing inside a home is ever read or written as root, only as that person's uid: their agent may plant
a link there. bb's code is minted with bb's own local token read as that person in their namespace; only the code
leaves it.

**C. The entrance.** `1ma-web`: the bundled Caddy, always on, port 443 only, TLS-ALPN certificates, its admin API on a
unix socket. Company host `<generation>.<zone>`: `/join`, `/team` and the page files (`/_pages/`) go to `1ma-entry`, all
else is 404. Person host `<slug>.<generation>.<zone>` goes to that person's door; the `Authorization` header is dropped
(a leaked local token must be useless from outside), `/internal*` and `/install.sh` are 404. The address of a removed
person passes a known page file, answers 404 to any other name under `/_pages/`, and shows one page for everything else.
The Caddyfile is written whole by the helper from the registry, validated, reloaded. DNS: the company record and a
wildcard under it.

`1ma-entry`: a small Node service without dependencies and without storage, on a unix socket; it draws pages and calls
the helper.

- `/join#<token>`: opening it spends nothing (chat previews open links). One button sends the token by POST; the
  answer redirects to `https://<slug>…/pair#code=…`, where bb signs the browser in. A server that is still starting
  answers "try again in a minute" and the link stays good. Wrong, used and expired links look the same.
- `/team`: people and the company's AI key. One administrator, no roles. The key goes to the gateway over a unix
  socket, is checked and saved there, and is never shown again.
- Every POST needs the exact `Origin`; the Team cookie is `__Host-`, Secure, HttpOnly, SameSite=Strict; no scripts
  from elsewhere; no caching of pages and answers. The page files hold nothing about a person or a company and are
  cached by the hash in their name.

**The administrator.** The Team page replaces block 1's key page in Telegram; `cloud/setup`'s page, links, lease, gate
and their units are deleted, port 443 is simply open. `1ma cloud key-link` becomes `admin-link`: the company bot sends
the responsible person their link privately, as it sends the key link today; the link is never in the command's output,
because that output reaches a model. Employees need no Telegram.
A new responsible person is one operation, the existing `change-responsible <company> <phone>`: first the old Team
session, the administrator's unused links and the administrator mark end, then the new phone is enrolled, and only then
`admin-link` works again. It creates a new person, or takes the one whose 1ma address is given (an address is unique, a
name is not). The predecessor stays an ordinary employee until removed. After a recovery the company stays paused, as
today, and `admin-link` refuses until the operator has confirmed the responsible person and resumed.

**D. The person's 1ma.** `service.mjs person <home>` in the same bundle (`cloud/bundle/person.mjs`): the company
service's closed environment plus `BB_APP_URL`. At every start it re-applies only what keeps the product working
(our model provider on, then waited for; sign-in required; updates by us only; idle sessions closed after 5 minutes);
everything else is the employee's own setting and never stops the server. Then it checks that an anonymous request gets
401; only that check can stop it. The first run is no separate mode: the lock closes the server from its first second
and the door is shut while the person is `adding`. 1ma's plugins and bb's normal ones are on; bots, routines
and an own Telegram bot work as in the desktop app.

**The sign-in lock** (`desktop/patches/0051`, needs the owner's consent). In bb "require sign-in" is a switch of the
person who owns the server, and their agent can flip it too. Off means everybody who knows the address is the owner.
The patch makes sign-in required whenever the root-owned file `/etc/1ma-managed-sign-in` exists, whatever the settings
say (an environment variable would not hold: bb reloads its environment from the person's own folder). With the same
flag the expired-session screen says "Ask your administrator for a new link." instead of naming a server command.
Without the file, as on every desktop, nothing changes. Without the consent: a second check in Caddy that leans on a
side effect of bb, larger and weaker.

**E. Leaving and returning.** `remove`: state saved → door closed (open tabs die) → model key deleted → server, agents
and every process of that user stopped → Caddy answers "Your access has ended." → last copy, after the answer. It never
waits for a copy or an update. `link`: `resetting` → door closed → bb's sign-ins revoked → private restart with a new
local token (this also ends plugin connections and codes that bb does not track) → checked empty → `active` → door open
→ new invite. It ends links, codes and sessions; it does not search the home for a routine or bot a stranger left. For
that the runbook has a containment page: Remove first, then the company bot and the vendor key or seat, look, return.
Day 30: home, user, key and that person's snapshots are erased: `restic forget` by tag, then a prune that leaves no
unused data; `erased` is written only after the prune succeeded, and a failed step is repeated daily and reported by
health. Outside our reach stays the storage provider's own snapshot of the whole box: seven daily ones, so about a week,
longer if the provider skips a day. Приёмка says so.
The company's formal request for one person's chats is a runbook for us, no button and no code.

**F. Models by key.** Vendor key only in `1ma-proxy` and, as today, in the company's encrypted copy; no employee, agent
or output sees it. Each person has an own internal key, so removal cuts it and the log says whose request failed. The
employee's agent is OpenCode, the same pinned version as the bots. New:

- real streaming;
- a smaller reservation from bounds that are already verified and enforced: whole window at the input price plus the
  capped answer at the difference, `C×i + min(C,M)×max(0, o−i)`. Today the whole window is held at the higher price,
  and a few people at once would hit the monthly limit without spending it. Where a bound is missing, as today;
- plain error texts ("No AI key is set. Ask your company administrator.");
- our own key for a client without one: `1ma cloud ai-key <company>` takes it through the existing secret form, hands it
  to that company's gateway by the same check as the Team page and keeps it nowhere else. One key per company. The
  chosen vendor's terms are checked before the first one is bought.

The bots' path keeps its behaviour. All upstream calls go through one function `upstream(data, signal)`: the
anonymizer block changes only that.

**G. Own subscriptions, second step, last package.** Pinned, unmodified Claude Code and Codex; each employee signs in to
their own seat; we never read the login. Both programs' config folders are fixed at launch; the two credential files are
left out of every copy wherever they lie in the home, and an in-place rollback keeps the live ones. After a lost server
the employee signs in again. bb shows "Sign in" only during first setup, so a second small bb patch puts the same button
in Settings → Providers (a separate consent of the owner). Released only after Anthropic has answered that this panel on
our server is fine and the owner has accepted the commercial terms. Traffic of a seat goes past the gateway: no monthly
limit and no anonymizer for it.

**H. Copies, updates, health.** One restic snapshot per person, staged as that person in a folder outside the home
filesystem and hidden from their server, so one can be erased alone. Recovery of a person from an older copy always ends
with the same reset as New link: old sign-ins do not come back.
Update: doors closed → everyone paused with the pause that exists (Telegram, routines, hooks of 1ma's bots) plus bb's two
timed plugins (automations, scheduled send) switched off where they were on → nobody busy (else `turns_busy`, all as
before) → checkpoint → switch → everyone started and checked, still paused → only when all passed: pause off, doors
open. Any failure returns everyone, still paused, then opens. The pause is saved in the data, so a new version starts
with it.
Units become links into the release, so an update can fix them (today they are copied once at installation). Health adds
two optional checks, `people` and `web`, every minute with a short limit per person; an own 1ma that answers without
sign-in has its door closed at once. A repaired person's unit is reported as `person`, without a name. `create` gets a
server size; the number of people a size carries comes from the measurement and counts memory, home disk, staging and
the homes of people removed less than 30 days ago.

## Work packages

Workers: GPT Astra, high reasoning, one worktree and one PR each. Review: Claude Opus, high. Each proof below is seen
red once without its mechanism; live-server proofs run on GitHub's Ubuntu 24.04 with real systemd, nothing on the
owner's workstation. bb's own tests for the patches already run in `desktop-tests.yml` for every change under
`desktop/`.

| #   | What                                                                                                                                                                               | Files                                                                                                                                                                                                                       | After                                     | Proof                                                                                                                                                                                                                                                                                                                             |
| --- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1   | CI covers every company file; the upgrade fixture changes a real unit setting; measurement: memory and start time of 1, 5 and 10 servers of today's bundle, idle and during a turn | `.github/workflows/ci.yml`, `cloud/people/measure.sh`                                                                                                                                                                       | «ок»                                      | a change only in `cloud/backup` starts the VM job; numbers in the job summary → first caps; the owner hears the price                                                                                                                                                                                                             |
| 2   | Sign-in lock and its text                                                                                                                                                          | `desktop/patches/0051`                                                                                                                                                                                                      | consent 1                                 | both switches off, environment reloaded → anonymous 401; without the file unchanged                                                                                                                                                                                                                                               |
| 3   | Person's space: users, namespaces, home filesystem, helper, sweep; a stand-in server and gateway answer in the drill                                                               | `cloud/people/*`, `provision/bootstrap`, `bundle/build.sh` (its copy line)                                                                                                                                                  | 1                                         | attack drill: agent of A against B's files, processes, ports, sockets, metadata, planted links; A fills memory and disk, B answers; add, New link, return, each interrupted once                                                                                                                                                  |
| 4   | Person mode of the bundle, joined with 3                                                                                                                                           | `cloud/bundle/{person,service}.mjs`, `bundle/build.sh` (its copy line)                                                                                                                                                      | 2, 3                                      | starts after the employee changed any setting, also our provider; stays closed; company smoke unchanged                                                                                                                                                                                                                           |
| 5   | Keys per person, streaming, reservation, texts, `upstream()`, our own key; the setup gate still works                                                                              | `cloud/proxy/*`, `controller/*` and `plugins/1ma-cloud/*` for `ai-key`                                                                                                                                                      | 3                                         | first text before the end of the answer; removed key refused at once; limit not passed by parallel calls at the edge, a grown prompt or a lost usage report; key in no page, output, chat or log                                                                                                                                  |
| 6   | Entrance, join, Team, `admin-link`, change of the responsible person; the whole setup gate deleted                                                                                 | `cloud/web/*`, `cloud/setup/*`, `bundle/{build.sh,smoke.sh}`, `proxy/{server.mjs,install,*.service}`, `provision/{init,hetzner,vm,operations,release}`, `backup/backup` (gate names), `controller/*`, `plugins/1ma-cloud/*` | 4, 5, mockup                              | headless browser: link → own 1ma; reuse, expiry, preview; New link ends old link, unused code, cookie, open tab, Team cookie; colleague's page cannot post; handover interrupted half-way, two equal names, after a recovery                                                                                                      |
| 7   | Copies, erase, all-or-nothing update, units from the release                                                                                                                       | `backup/*`, `provision/{release,release-check.mjs,bootstrap}`                                                                                                                                                               | 6                                         | nearly full home is copied and restored; prune fails after forget → not `erased`, retried; every remaining snapshot searched: nothing, the neighbour intact; second person fails → all on the old version, a due routine and a waiting Telegram message done exactly once; Remove during that update stays removed after a reboot |
| 8   | Health, server size, final caps, runbook, the «Приёмка» run                                                                                                                        | `health/*`, `provision/operations.mjs`, `controller/*`, `plugins/1ma-cloud/*`, runbook                                                                                                                                      | 7                                         | points 1–5 of «Приёмка» end to end with a stand-in model, screenshots for the owner                                                                                                                                                                                                                                               |
| 9   | Own subscriptions                                                                                                                                                                  | bundle, second bb patch, credential files in `backup/*`                                                                                                                                                                     | 7, consent 2; release: Anthropic's answer | stand-in programs: credentials absent from nightly and checkpoint copies, kept by a failed update, gone after erase; one real sign-in by the owner at the common test                                                                                                                                                             |

Changed after the approval (22.12.2026): company code is closed from now on, so packages 3–9 and this plan live in the
private repository; package 1 is only the measurement, on a temporary public branch that is not merged; the CI filter is
solved by the private repository's own workflow; the real unit change of the upgrade fixture moves to package 7; both bb
patches (0051 and 0052) go in one public PR as package 2.

Measured (22.12.2026, two runs with 1, 5 and 10 servers): one person's 1ma takes about 0.5 GB at rest
and up to 1 GB while it works; it returns to 0.5 GB within about ten minutes after the last answer. First caps for
packages 3 and 8, with a third of the people working at once and people taking turns: 8 GB → 6 people, 16 GB → 14.
4 GB is not offered for own 1ma. These are calculated from the measurement (at most 10 servers were run), so package 8
confirms them on the target size with the full gateway, network spaces and copies. Everybody starting at once: 10
servers gave their first answers after 33–40 s. The shared program files take 673 MB once, a new person's home about
16 MB; a home is created empty, never from the system's template folder.

Order: 1 and 2 at once; 3; 4 and 5 side by side; 6; 7; 8 and 9 side by side. At most three tasks at once across all
blocks; two tasks never change the same files, `ci.yml` included. The mockup of Team, join and every changed text is
agreed with the owner before 6, and the finished pages get one look by a fresh helper on the rendered screens.

Meets the other two blocks at: `upstream()` (anonymizer, free after 5), `registry.json`, the namespace rules and the
Team page (collaboration, free after 7). Their plans build on this one and do not change those files earlier.

## Before a real client (not in this block)

- A separate domain for client servers instead of a name under our site: cookies and the certificate quota (50 new
  names per domain a week) should not be shared. About $6–12 a year; the owner decides at the common test.
- Data processing agreement and wording for employees: the companies' lawyers and ours.
- The common test of all three blocks on a paid server: the owner's first real run, with a real key, a real seat and the
  storage provider's snapshot plan looked at. Then installation on a client's own server.

## Left out on purpose

Own passwords or accounts; containers; a server per person; a second administrator; showing a link twice; history of
administrator actions; an export button; night-time update scheduler; per-person versions or rollback; per-person
restore command; egress allow list; warnings to the owner about single employees by name; estimating a request's price
from its size.
