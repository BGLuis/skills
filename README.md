<div align="center">

<!-- Badges de Status do GitHub -->
![GitHub Stars](https://shieldcn.dev/github/stars/BGLuis/skills.svg?variant=secondary&size=sm)
![GitHub Forks](https://shieldcn.dev/github/forks/BGLuis/skills.svg?variant=secondary&size=sm)
![Watchers](https://shieldcn.dev/github/watchers/BGLuis/skills.svg?variant=secondary&size=sm)
![License](https://shieldcn.dev/github/license/BGLuis/skills.svg?variant=ghost&size=sm)

<br/>

<!-- Badges das Tecnologias Utilizadas -->
![Agentskills](https://shieldcn.dev/badge/Standard-agentskills.io-blue.svg?logo=false&variant=secondary&size=sm)
![Claude Code](https://shieldcn.dev/badge/Agent-Claude_Code-D97706.svg?logo=claude&variant=branded&size=sm)
![Gemini CLI](https://shieldcn.dev/badge/Agent-Gemini_CLI-4285F4.svg?logo=googlegemini&variant=branded&size=sm)
![GitHub Copilot](https://shieldcn.dev/badge/Agent-GitHub_Copilot-181717.svg?logo=githubcopilot&variant=branded&size=sm)
![Cursor](https://shieldcn.dev/badge/Agent-Cursor-000000.svg?logo=cursor&variant=branded&size=sm)

  <h3>BGLuis Agent Skills</h3>
  Coleção de habilidades autorais, modulares e portáteis para agentes de inteligência artificial.
</div>

---

# 📖 Sobre

Este repositório reúne as **Agent Skills autorais criadas e mantidas por [@BGLuis](https://github.com/BGLuis)**, projetadas sob a especificação aberta [agentskills.io](https://agentskills.io). A exceção é a `find-docs`, adaptada da [skill oficial do Context7](https://github.com/upstash/context7/tree/master/skills/find-docs), da Upstash.

Cada habilidade foi desenvolvida para solucionar gargalos frequentes de precisão, contextualização e autonomia em agentes de codificação como **Claude Code**, **Gemini CLI / Antigravity**, **GitHub Copilot**, **Cursor** e outros.

### Pilares de Design:
1. **Portabilidade Universal:** Descreve ações sem acoplar a nomes específicos de ferramentas de uma IA proprietária.
2. **Divulgação Progressiva:** Mantém o `SKILL.md` enxuto; heurísticas e referências longas são carregadas sob demanda a partir de `references/`.
3. **Limites Negativos Estritos:** Cada gatilho semântico define expressamente o que a skill **NÃO** deve fazer, prevenindo superativações e falsos positivos.

---

# 📋 Motivo

O projeto nasceu da necessidade de centralizar, versionar e compartilhar procedimentos de engenharia de alta qualidade para assistentes de IA em uma única fonte da verdade (`Single Source of Truth`).

---

# 💻 Como Instalar e Usar

### Método 1: Via CLI Oficial da Comunidade (`npx skills`)

Compatível automaticamente com Claude Code, Gemini CLI, Copilot, Cursor, Zed, Amp, Cline, etc.:

```sh
# Instalar interativamente (escolha quais agentes e quais skills ativar):
npx skills add BGLuis/skills

# Ou instalar apenas uma skill específica (ex: docker-optimizer):
npx skills add BGLuis/skills --skill docker-optimizer
```

> **Skills com dependências:** o `npx skills --skill <nome>` instala apenas a skill informada e não resolve dependências automaticamente. Para skills dependentes, informe as dependências juntas (ou use o `install.sh --skill <nome>` ou o ZIP da release, que já trazem tudo):
>
> - `technical-report`: `--skill technical-report --skill technical-diagrams`
> - `technical-issues`: `--skill technical-issues --skill technical-report --skill technical-diagrams`
> - `resolve-issues`: `--skill resolve-issues --skill review-pull-requests --skill technical-report --skill technical-diagrams`
> - `resolve-pull-requests`: `--skill resolve-pull-requests --skill resolve-issues --skill review-pull-requests --skill technical-report --skill technical-diagrams`
> - `review-pull-requests`: `--skill review-pull-requests --skill resolve-issues --skill technical-report --skill technical-diagrams`

---

### Método 2: Via Script Instalador Universal (`install.sh`)

Ideal para ambientes Linux e macOS com criação e atualização automática de links simbólicos:

```sh
# Instalação rápida via curl:
curl -fsSL https://raw.githubusercontent.com/BGLuis/skills/main/install.sh | bash

# Ou instalação local após clonar o repositório:
git clone https://github.com/BGLuis/skills.git
cd skills
./install.sh
```

---

### Método 3: Baixar o ZIP da Release

Cada [release](https://github.com/BGLuis/skills/releases/latest) traz `all-skills.zip` (todas as skills) e um `<skill>.zip` por skill, sem precisar de git, Node ou `curl | bash`. Os nomes não levam versão, então o link `latest/download` é estável:

```sh
# Todas as skills (cada uma vira uma pasta em ~/.claude/skills):
curl -fsSLO https://github.com/BGLuis/skills/releases/latest/download/all-skills.zip
unzip all-skills.zip -d ~/.claude/skills

# Ou só uma skill (ex: docker-optimizer):
curl -fsSLO https://github.com/BGLuis/skills/releases/latest/download/docker-optimizer.zip
unzip docker-optimizer.zip -d ~/.claude/skills
```

> Os ZIPs individuais de skills com dependências (`technical-report`, `technical-issues`, `resolve-issues`, `resolve-pull-requests` e `review-pull-requests`) já incluem automaticamente as pastas das skills dependentes — basta extrair o ZIP. O `install.sh --skill <nome>` também instala todas as dependências juntas.

---

# 📦 Catálogo de Skills

| Skill | Descrição & Gatilho Principal | Foco & Recursos |
| :--- | :--- | :--- |
| [`create-skill`](./skills/create-skill/SKILL.md) | Cria, audita, padroniza e repara Agent Skills contra o *composition cliff*. | Meta-skill, arquitetura hub+symlink, portabilidade entre Claude/Gemini/Copilot. |
| [`docker-optimizer`](./skills/docker-optimizer/SKILL.md) | Gera, revisa e ajusta `Dockerfile` e `compose.yaml`: imagens mínimas, builds com cache, containers endurecidos e máxima performance com poucos recursos. | Exemplos validados (Node, Python/uv, Go, Rust, Java) com números medidos, tuning de runtime sob limites (heap, workers, GOMAXPROCS), hardening de compose e cache em CI. |
| [`find-docs`](./skills/find-docs/SKILL.md) | Consulta documentações, APIs e SDKs atualizados em tempo real via Context7. | Evita alucinações de bibliotecas modernas, com limites negativos rigorosos. |
| [`github-actions`](./skills/github-actions/SKILL.md) | Constrói, audita e otimiza pipelines de CI/CD em `.github/workflows/`. | Segurança (permissões mínimas, SHA pins, OIDC, `cache-mode`), máximo desempenho com o mínimo de minutos (menos jobs, cache correto, runners certos), exemplos medidos em runners reais. |
| [`github-repo-setup`](./skills/github-repo-setup/SKILL.md) | Gera e padroniza, de forma interativa, README (um arquivo por idioma), LICENSE, CONTRIBUTING, CODE_OF_CONDUCT, SECURITY, SUPPORT, CHANGELOG, templates de Issue/PR, FUNDING e CODEOWNERS. | Modelos próprios em pt-BR e en, imagens só do `shieldcn.dev` (banner, badges claro/escuro, contribuidores), licença pela API do GitHub e validador de README (`scripts/validate_readme.py`). |
| [`resolve-issues`](./skills/resolve-issues/SKILL.md) | Resolve issues do GitHub de ponta a ponta — uma issue, várias ou um epic com sub-issues — e entrega commits locais, sem push, revisados por um subagente até não restar nenhum apontamento. Depende da `review-pull-requests`, da `technical-report` e da `technical-diagrams`. | Contexto completo da issue (`scripts/issue_context.py`: comentários, parent, bloqueios, PRs que já a fecham e a árvore de sub-issues em ordem, com o conteúdo de cada uma), agrupamento por causa raiz (epic num branch com um commit por sub-issue, issues independentes em branches e worktrees separados, em paralelo quando possível), pesquisa em ordem fixa (precedentes no código, versão do lockfile, Context7, site oficial e changelog, busca web só como pista), critérios de aceite viram checagens antes do código, pausa para aprovar o plano só quando a issue é grande, ambígua, destrutiva ou diverge da documentação, e ciclo de revisão independente com a `review-pull-requests` (um revisor novo por rodada; só termina sem apontamentos, bloqueantes ou não). |
| [`resolve-pull-requests`](./skills/resolve-pull-requests/SKILL.md) | Corrige um PR aberto até ficar pronto para merge: todo o feedback de revisão, os checks falhando e os conflitos, conferindo que ainda atende as issues que fecha, com o resultado revisado por um subagente antes do push. Depende da `review-pull-requests`, da `resolve-issues`, da `technical-report` e da `technical-diagrams`. | Feedback dos quatro lugares onde ele vive (`scripts/pr_context.py`: threads, comentários inline fora de thread, resumos de revisão e conversa, com o que é novo desde o último commit e os comandos de fetch e push do repositório certo, inclusive em forks), triagem com o vocabulário do Conventional Comments, commits novos sem reescrever o histórico, merge da base nos conflitos, falha de CI reproduzida localmente, ciclo de revisão independente com a `review-pull-requests` sobre o PR inteiro (só termina sem apontamentos), push só após confirmação, respostas em rascunho para aprovar e threads resolvidas só depois do CI passar. |
| [`review-pull-requests`](./skills/review-pull-requests/SKILL.md) | Revisa um PR aberto por outra pessoa e avalia se ele é coerente com o projeto (arquitetura, `AGENTS.md`, ADRs, a issue que diz fechar), correto, testado, seguro e digno de merge. Depende da `resolve-issues`, da `technical-report` e da `technical-diagrams`. | Contexto da revisão (`scripts/review_context.py`: autor e grau de confiança, arquivos que executam no build/teste/instalação, tamanho, arquivos de código empurrados acima de 1000 linhas, código sem teste, revisões, threads e conversa anteriores), código de autor externo lido por inteiro antes de rodar qualquer coisa, garantias do PR conferidas contra o que o código impõe, estrutura e complexidade (casos especiais enxertados, indireção sem ganho, contratos de tipo frouxos, reformulações que apagam código), quatro checagens de pesquisa obrigatórias (dependências novas ou alteradas contra registros e OSV em `scripts/dependency_diff.py` — versão desatualizada, yanked, depreciada ou com vulnerabilidade —, APIs depreciadas na versão instalada, uso contra a documentação e regras de versão do projeto), probes descartáveis num worktree, comentários com rótulo e peso (Conventional Comments), resumo com o que foi e o que não foi rodado, rascunho validado contra o diff ao vivo e postado de uma vez só após aprovação (`scripts/post_review.py`), nova revisão depois do push do autor e modo para commits locais ainda sem push. |
| [`technical-diagrams`](./skills/technical-diagrams/SKILL.md) | Desenha diagramas Mermaid (fluxograma, sequência, estados, ER, contexto e containers) dentro do Markdown que o GitHub renderiza, para relatórios técnicos, descrições de PR, `ARCHITECTURE.md`, design docs e ADRs. | Tipo escolhido pela pergunta do leitor, código lido antes de desenhar, cada nó ancorado em `arquivo:linha`, diretório ou símbolo num comentário `%% @id:` invisível no render, orçamento de tamanho (alvo 9 nós / 12 arestas), antes/depois para PRs, regras de lanes para visões de arquitetura e validador (`scripts/validate_diagrams.py`: âncoras conferidas no código com `--repo-root` — símbolo precisa ser uma definição, não uma menção —, tipos e sintaxe que o GitHub renderiza, e render real em SVG/PNG com `mmdc` ou Docker, relatado como pulado quando não há renderizador). |
| [`technical-issues`](./skills/technical-issues/SKILL.md) | Transforma uma análise ou auditoria técnica em issues do GitHub (uma issue ou epic + sub-issues) em vez de um relatório. Depende da `technical-report` e da `technical-diagrams`. | Mesma fundamentação da `technical-report`, segue as regras de issue do repositório (perfil lido do `AGENTS.md`, dos formulários e das issues recentes), rascunhos validados (`scripts/validate_issues.py`: critério de aceite com verificação nomeada, sem termo vago e com linha de base, viabilidade provada em cada tarefa e `arquivo:linha` conferido no commit base com `--repo`), deduplicação, achados de segurança fora de issues públicas, prévia com confirmação e publicação retomável (`scripts/publish_issues.py`) com sub-issues e bloqueios nativos. |
| [`technical-report`](./skills/technical-report/SKILL.md) | Elabora relatórios técnicos estruturados em `docs/reports/`, fundamentados em documentação oficial e precedentes do código, no idioma definido pelo repositório ou escolhido pelo usuário. Depende da `technical-diagrams`. | Análise, auditoria e pós-implementação ancorados em `arquivo:linha` e fontes `[Fn]`, com protocolo de medição de desempenho, rótulos em en/pt-BR e validador de forma (`scripts/validate_report.py`). |
| [`testing-strategy`](./skills/testing-strategy/SKILL.md) | Cria e audita suítes de teste para verificação de intenção real de regras de negócio e torna-as rápidas e baratas de executar. | Doutrina agnóstica de testes (falsificabilidade, mutation e property-based testing, orçamento de desempenho) com referências para JS/TS, Python, Go e Rust. |
| [`ui-design-system`](./skills/ui-design-system/SKILL.md) | Aplica regras numéricas e fundamentadas para consistência visual de UI: escalas de cor e tokens semânticos, grades de espaçamento, proporção de `border-radius` e escala tipográfica. | Fontes nomeadas (Tailwind, Radix Colors, Material Design 3, WCAG, Apple HIG, *Refactoring UI*), checklist de revisão e exemplos antes/depois. |
| [`web-performance-optimizer`](./skills/web-performance-optimizer/SKILL.md) | Audita e otimiza a performance real de sites com limiares de Core Web Vitals e benchmarks públicos (CrUX, HTTP Archive, Lighthouse, WebPageTest). | Depuração por navegador e dispositivo (HAR, Firefox Profiler, particularidades do Safari/iOS), formatos de imagem, lazy-loading e resource hints. |
| [`webxr-optimizer`](./skills/webxr-optimizer/SKILL.md) | Otimiza, revisa e depura sites WebXR (VR/AR) em three.js, React Three Fiber/`@react-three/xr` ou WebXR puro para Meta Quest, Apple Vision Pro, Android XR e celulares ARCore. | Budgets de frame e fluxo de profiling da Meta, matriz de recursos por dispositivo verificada em fonte primária, armadilhas de input (pinça do Vision Pro), testes com IWER e scanner de APIs depreciadas (`scripts/scan_deprecated.py`). |

---

# 🔄 Como Atualizar

### Via `npx skills`

```sh
# Atualiza todas as skills instaladas:
npx skills update

# Ou apenas uma skill específica:
npx skills update docker-optimizer
```

### Via `install.sh`

Com links simbólicos (padrão), um `git pull` no repositório já atualiza as skills existentes. Execute o `install.sh` novamente para vincular skills novas e para refazer as cópias caso tenha usado `--copy`:

```sh
# Instalação via curl (hub em ~/.agents):
git -C ~/.agents pull
~/.agents/install.sh

# Instalação a partir de um clone local:
cd skills
git pull
./install.sh
```

---

# 🤝 Contribuidores

<a href="https://github.com/BGLuis/skills/graphs/contributors">
  <img alt="Contribuidores" src="https://shieldcn.dev/contributors/BGLuis/skills.svg?title=false&preset=transparent&border=false&mode=light"/>
</a>

---

# 📄 Licença

Distribuído sob a licença [MIT](./LICENSE). A `find-docs` deriva do Context7, © 2021 Upstash, Inc., também MIT: o aviso original está em [`skills/find-docs/LICENSE`](./skills/find-docs/LICENSE).
