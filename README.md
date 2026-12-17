# テーマ株ボード

自分で決めたテーマごとに銘柄を選び、等ウェイトのテーマ指数を作って比べる、自分専用の株アプリです。
Windows（Edge / Chrome）と iPhone（Safari）の両方で使えます。対象は東証プライム・スタンダード。

## できること

| 画面 | 内容 |
|---|---|
| テーマ比較 | 1週間・1ヶ月・3ヶ月・6ヶ月・1年の騰落率ヒートマップ（TOPIX比にも切替）、テーマごとのローソク足カード、全テーマの重ね合わせチャート |
| テーマ詳細 | テーマ指数のローソク足（日足/週足、移動平均、TOPIX重ね）、構成銘柄の期間別騰落率。「採用」を外すとその銘柄を除いた指数に即座に計算し直す |
| 銘柄比較 | 3社程度を選び、値動きと「割安度」「成長性」を並べる（タブで切替、各行で有利な値に◎） |
| テーマ編集 | テーマの作成・並べ替え・削除、銘柄の追加（コード・社名・33業種で検索、プライム/スタンダード絞り込み） |
| 設定 | GitHub同期、今すぐデータ更新、上昇色（赤/緑）、テーマのバックアップ |

### テーマ指数の計算
- 採用銘柄の **等ウェイト・毎日リバランス**：各日の「前日終値比」を全銘柄で単純平均して積み上げる
- 始値・高値・安値も同じく前日終値比の平均で作る（ローソク足として描ける）
- 期間チャートは期間の起点（開始日以前で最後の営業日の終値）を 100 として表示
- 株価は分割・配当調整済み（yfinance の auto_adjust）
- ベンチマークは TOPIX連動ETF（1306）

## 仕組み

```
GitHub Actions（平日18時ごろ＋テーマ保存時）
  └ scripts/update_data.py
      ├ JPXの上場銘柄一覧 → data/universe.json（プライム・スタンダードのみ）
      ├ yfinance 日足2年分 → data/prices/<コード>.json（テーマ内の銘柄＋1306）
      └ yfinance 財務     → data/fundamentals.json
  └ GitHub Pages に公開 → スマホ・PCのブラウザで開く

アプリでテーマを保存 → GitHub の config/themes.json を更新
  → Actions が新しい銘柄の株価だけ取得（2〜3分）→ 全端末に反映
```

## 初回セットアップ（30分ほど）

### 1. リポジトリを作る
1. GitHub にログインし、右上「＋」→「New repository」
2. 名前は `theme-kabu` など。**Public** を選ぶ（無料の GitHub Pages は公開リポジトリのみ）
3. 「uploading an existing file」から、このフォルダの中身を全部ドラッグして「Commit changes」
   - `.github` フォルダが入らなかった場合：「Add file → Create new file」でファイル名に `.github/workflows/update.yml` と入力し、中身を貼り付けて保存

### 2. GitHub Pages を有効にする
1. リポジトリの「Settings」→「Pages」
2. 「Build and deployment」の Source を **GitHub Actions** にする

### 3. 最初のデータ取得
1. 「Actions」タブ →（初回は緑のボタンでワークフローを有効化）
2. 左の「データ更新と公開」→「Run workflow」
3. 5〜10分で完了。`https://<ユーザー名>.github.io/theme-kabu/` で開ける

### 4. 同期の設定（テーマを iPhone と Windows で共有する）
1. GitHub 右上のアイコン →「Settings」→「Developer settings」→「Personal access tokens」→「Fine-grained tokens」→「Generate new token」
2. Repository access：**Only select repositories** で `theme-kabu` だけ選ぶ
3. Permissions：**Contents** と **Actions** を「Read and write」
4. 有効期限を決めて作成し、表示された `github_pat_...` をコピー
5. アプリの「設定」タブで、ユーザー名・リポジトリ名・トークンを入れて「保存して接続テスト」
6. iPhone と Windows のそれぞれで一度ずつ入力する（トークンは各端末のブラウザ内にだけ保存）

### 5. アプリとして置く
- **iPhone**：Safari でページを開く → 共有ボタン →「ホーム画面に追加」
- **Windows**：Edge なら「…」→「アプリ」→「このサイトをアプリとしてインストール」、Chrome ならアドレスバー右のインストールボタン

## 注意
- 株価・財務は Yahoo!ファイナンス（yfinance、非公式）から取得しています。欠損や遅れがあり得るので、投資判断の前に決算資料で確かめてください（銘柄比較の社名から株探を開けます）。
- 公開リポジトリなので、テーマの中身と取得したデータは URL を知っている人には見えます。個人利用の範囲で使ってください。
- トークンの有効期限が切れたら作り直して、各端末の設定に入れ直してください。
- データ取得を手元で試す場合：`pip install -r requirements.txt` → `python scripts/update_data.py`
