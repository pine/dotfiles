# CLAUDE.md

このファイルは、このリポジトリのコードを扱う際に Claude Code (claude.ai/code) へ指針を与える。

## 概要

これは個人用の dotfiles リポジトリである（他の人が使うことは想定していない）。macOS（Apple Silicon）の開発環境をセットアップするインストーラーで、設定ファイルを `$HOME` へシンボリックリンクし、Homebrew と Mac App Store のパッケージやバージョンマネージャーをインストールし、セットアップ用のスクリプトを実行する。Python で書かれており、uv で実行する。

## インストーラーの実行

```sh
# フルインストール（通常の入口）
./bin/install.sh

# 特定のタスクだけを実行する
./bin/install.sh brew home fish
```

インストーラーは冪等であり、何度実行しても安全である。

## 開発

開発用のコマンド（lint など）は README.md に置いている。ここに重複して書かず README.md に置いたままにし、更新する場所を 1 か所に保つ。

## アーキテクチャ

### 実行の流れ

1. `bin/install.sh` は薄いラッパーである。`uv` がインストールされていることを確認し、`df` パッケージを実行する（`uv run --frozen --no-dev python -m df "$@"`）。`--frozen` は環境を厳密に `uv.lock` から構築するため、インストール時に依存関係を再解決したり `uv.lock` を書き換えたりすることはない。`--no-dev` は dev 依存グループを除外する。`uv run` は既定でこのグループも同期するが、dotfiles のインストールで ruff のようなツールまで入れてはならないためである。
2. `df/cli.py`（オーケストレーター）は、実行するタスクを決め（CLI 引数、なければすべて）、`Context` を構築し、選ばれた各タスクをそのフェーズに沿って実行する。

### タスク層（`df/tasks/`）

すべてのタスクは `df/tasks/` 内の `Task` のサブクラスである。`df/tasks/__init__.py` の `PYTHON_TASKS` リストが唯一のレジストリであり、有効なタスク名の集合と実行順序の両方を定義する。`./bin/install.sh` を引数なしで実行するとすべてのタスクを実行する。引数は対象を絞り込むが順序を入れ替えることはなく、認識できない名前は黙って何もしないのではなくエラー（終了コード 2）になる。

- `df/tasks/base.py` — `Task` 基底クラス。3 つのフェーズ（`before` → `run` → `after`）を持ち、それぞれにタスク全体の形式（`before`/`run`/`after`、1 回だけ呼ばれる）とプロジェクトごとの形式（`before_project`/`run_project`/`after_project`、プロジェクトごとに `Project` を渡して呼ばれる）がある。1 つのフェーズの中では、まずタスク全体のフックが呼ばれ、次に各プロジェクトについてプロジェクトごとのフックが呼ばれる。すべてのフックは既定で何もしないため、タスクは必要なものだけをオーバーライドすればよい（git タスクは `run_project` だけを実装している）。
- `df/tasks/__init__.py` — `PYTHON_TASKS: list[Task]`。順序付きのレジストリ。タスクを追加するには、そのインスタンスをここに追加する。
- `df/context.py` — `Context`（パス/環境）と `Project`。**`Project`** は設定/リソースの 1 つの取得元であり、`main`（このリポジトリ）と `work`（会社のリポジトリ）がある。タスクは `ctx.projects` をループし、各プロジェクトの設定を独立に処理する（取得元をまたいで設定をマージすることはない）。`Project.config(name, model)` は YAML ファイルを読み込んで Pydantic モデルで検証し、型付きのモデルインスタンスを返す（ファイルがない場合と空の場合はどちらも「設定なし」として扱い、`None` を返す）。`Context` は `env` も保持する（解決済みの `work`/`personal` の名前で、スクリプトには `ENV_NAME` として渡される。このモジュールのプライベートな `_env_name()` が 1 回だけ計算し、その際に実行時の `os.environ` を直接読む）。
- `df/yaml_config.py` — `load_yaml(path)`（PyYAML）。ファイルがない場合や空の場合は `None` を返す。`Project.config` がこれをラップしている。
- `df/secrets/` — home タスクと gpg タスクの両方で使う `op:`/`infisical:` ソースの背後にある、共有のシークレット取得ヘルパー。バックエンドごとに分かれている: `onepassword.py`（`op_read(ref)`）と `infisical.py`（`infisical_get(name, project_id, env)`）。どちらも生のバイト列を返し、出力が空の場合は `RuntimeError` を送出する。バイト列をどこへ書き込む/パイプするかは呼び出し側の責任である。`infisical_get` は `infisical secrets get -o json` で取得し、stdout 全体が JSON としてパースでき、かつ要求したシークレットだけを含む場合に限って出力を受け入れ、値を保存されたとおりに返す（改行は付加しない）。この厳密なパースによって、余計な出力が配置されるファイルに混入するのを防いでいる。CLI はセッションの期限切れを検知すると、stdout を継承した子プロセスとして `infisical login` を自動で実行するため、ログインのメッセージがシークレットの前に出力される。そのような出力はパースに失敗し、取得は 1 回だけ再試行される。取得の前に、`infisical_get` はログイン状態を確認し、ログインしていなければ `infisical login` を対話的に起動する（プロンプトが見えるようにするため）。それでもログインしていないことが原因で取得に失敗した場合はログインして再試行するが、それ以外の理由による失敗（例: 誤った project_id）はログインを起動せずにそのまま表に出す。

設定のスキーマは Pydantic モデル（`extra="forbid"` により、未知のキーはタイプミスとして拒否される）であり、それを読み込むタスクと同じ場所で定義されている。

タスクの一覧: `home`（`df/tasks/home.py`。各プロジェクトの `config/home.yml` を `HomeConfig`/`HomeFile`/`HomeDirectory` モデルに読み込む — 後述の[ホームファイルの配置](#ホームファイルの配置-dftaskshomepy)を参照）、`git`（`df/tasks/git.py`。各プロジェクトの `config/git.yml` を `GitConfig`/`Repo` モデルに読み込む）、`script`（`df/tasks/script.py`。各プロジェクトの `config/script/files.yml` を `ScriptConfig`/`ScriptFile` モデルに読み込み、各エントリについて `ENV_NAME` を `work`/`personal` に設定して `resources/script/<name>.sh` を実行する）、`gpg`（`df/tasks/gpg.py`。各プロジェクトの `config/gpg.yml` を `GpgConfig`/`GpgKey` モデルに読み込む — 後述の[GPG 鍵のインポート](#gpg-鍵のインポート-dftasksgpgpy)を参照）、`mas`（`df/tasks/mas.py`。各プロジェクトの `config/mas.yml` を `MasConfig`/`MasPkg` モデルに読み込み、`before` で `mas list` を 1 回実行し、まだインストールされていないパッケージについてプロジェクトごとに `mas info`/`mas install` を実行する）、`brew`（`df/tasks/brew.py`。各プロジェクトの `config/brew.yml` を `BrewConfig`/`BrewOptions`/`BrewPkg` モデルに読み込み、`before` で Homebrew 自体のブートストラップと taps/`update`/`upgrade` の処理を行い、`run` で全プロジェクトの formulae/casks を処理する — まず `state: absent` のパッケージをすべて処理し、次に `state: present` のパッケージをすべて処理するため、アンインストールがインストールと名前の衝突で競合することはない）、`fish`（`df/tasks/fish.py`。設定ファイルはなく、fisher プラグインマネージャーをインストール/更新し、fish を既定のログインシェルに設定する）。

macOS のシステム環境設定（ダークモード、`defaults`）は、`script` タスク経由で `resources/script/pref.sh` が適用する。独立した `pref` タスクはない。

### 設定ファイル

`config/` には宣言的な YAML の設定が入っている。主なファイル:
- `config/brew.yml` — Homebrew のオプション、taps、formula/cask のパッケージ
- `config/home.yml` — `$HOME` に配置する dotfiles と、事前に作成するディレクトリ
- `config/script/files.yml` — 実行する `resources/script/` 内のシェルスクリプト
- `config/gpg.yml` — `resources/gpg/`、`op`、`infisical` からインポートする GPG 鍵
- `config/mas.yml` — `mas` でインストールする Mac App Store のパッケージ

### ホームファイルの配置（`df/tasks/home.py`）

各プロジェクトの `config/home.yml` には、`directories:` リスト（`before_project` で、ファイルを配置する前に作成される）と `files:` リスト（`run_project` で配置される）がある。`files:` の各エントリは Map であり、`file`/`op`/`infisical` のうちちょうど 1 つを設定して内容の取得元を指定する:
- `file:` — `resources/home/<path>` から配置する。既定の `strategy: symlink` ではシンボリックリンク `$HOME/<path> → resources/home/<path>` を作成し、`strategy: copy` では代わりにファイルをコピーする。
- `op:` — `op read <ref>` で内容を取得し、`$HOME/<path>` に直接書き込む。
- `infisical:` — `infisical secrets get` で内容を取得し、`$HOME/<path>` に直接書き込む。

3 つとも省略可能な `mode:`（chmod。書き込み後に適用される）を受け付ける。省略した場合、chmod は行わない。`file:` では、`mode:` は `strategy: copy` と組み合わせた場合にのみ意味を持つ。シンボリックリンクのパーミッションは chmod しても意味がないため、既定の `strategy: symlink` のまま `mode:` を設定すると設定の検証エラーになる。`op`/`infisical` はコマンドの出力が空の場合に例外を送出するため、シークレットの参照を誤って設定しても、以前に配置したファイルが空の内容で上書きされることはない。

home タスクは 2 つの取得元のファイルをマージする: このリポジトリと、会社の dotfiles リポジトリ（パスは `df/cli.py` の `CORPORATE_DIR` で定義）である。

### GPG 鍵のインポート（`df/tasks/gpg.py`）

`config/gpg.yml` には `keys:` リストがある。各エントリは Map であり、`file`/`op`/`infisical` のうちちょうど 1 つを設定して鍵データの取得元を指定する（公開鍵・秘密鍵のどちらでもよく、`gpg --import` が両方を扱う）。ホームファイルとは異なり、インポートする鍵には配置先のパスやモードがない。取得したバイト列はそのまま `gpg --import` にパイプされ、これは冪等である:
- `file:` — `resources/gpg/<path>` からインポートする。
- `op:` — `op read <ref>` で鍵データを取得してインポートする。
- `infisical:` — `infisical secrets get` で鍵データを取得してインポートする。

`op`/`infisical` は、home タスクと共有している `df/secrets/` の取得ヘルパーを再利用する。

home タスクと同様に、gpg タスクは各プロジェクトの `config/gpg.yml` を独立に処理する（main と会社の dotfiles リポジトリはそれぞれ独自の鍵リストを持つ。`config/gpg.yml` がないプロジェクトはスキップされる）。

### 環境の判定

- 環境は、現在のユーザー名に基づいて `work` か `personal` になる（`kazuki-matsushita` → `work`、それ以外 → `personal`）。この判定は 1 か所にまとまっており、`df/context.py` の `_env_name()` が `Context.env` に値を渡す。
- 一部の Homebrew パッケージには、該当する環境でのみインストールするための `env=` オプションがある。
- `resources/script/` 内のスクリプトは、環境変数 `ENV_NAME` を受け取る。

## 規約

### バージョンマネージャー

言語とツールのバージョン管理には **mise** を使う。言語ごとのバージョンマネージャーを導入してはならない — `sdkman`、`rbenv`、`nodenv`、`pyenv`、`jenv`、`goenv`、`plenv`、`phpbrew`、`tfenv` やその類はすべて使わない。このリポジトリはすでに `anyenv` とそのプラグインから移行済みであり、その残骸（brew の formulae、`resources/script/` のインストーラー、fish の `postconf.d` の shim）も削除済みである。それらを 1 つでも戻すと、いま mise が 1 か所で管理しているものが再び分散してしまう。

関係する要素:
- `mise` は Homebrew の formula としてインストールされる（`config/brew.yml`）。
- `resources/home/.config/mise/conf.d/shared.toml` は、home タスクが配置する共有の mise 設定である。
- `resources/home/.config/fish/config.fish` が mise を有効にする（`mise activate fish --shims`）。

mise でどうしても管理できないツールがある場合は、そのツール自身のバージョンマネージャーに頼るのではなく、そのツールを設定している場所にその旨を明記する。
