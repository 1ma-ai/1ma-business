# 1ma Business

Закрытая часть 1ma: то, что нужно администратору, команде или нашему хостингу.
Открытая часть, которой хватает одному человеку, живёт в публичном репозитории
[1ma-ai/1ma](https://github.com/1ma-ai/1ma) (MIT) и подключена сюда подмодулем
`core/`.

## Что здесь

```
cloud/                    серверы компаний: сборка, подпись, установка, контроллер
plugins/1ma-cloud/        страница управления серверами компаний
plugins/1ma-superagent/   Superagent
e2e/superagent/           сквозные тесты Superagent, только в GitHub Actions
design/plugins.json       углы, тени и тихий текст закрытых плагинов
docs/                     планы, исследования, решения и инструкции
core/                     публичный репозиторий на закреплённом коммите
```

## Начать

```sh
git clone --recurse-submodules https://github.com/1ma-ai/1ma-business.git
cd 1ma-business
corepack enable
pnpm install
pnpm run check
pnpm run build
```

В старой копии после `git pull` нужен `git submodule update --init`.

Правила для людей и агентов: [AGENTS.md](AGENTS.md). Лицензия:
[LICENSE](LICENSE).
