# CivilCore DB 2.0.6　GR Release Hub 公開引継ぎ

2026-12-25時点で未公開。利用者はGR Release Hubへ上げて既存利用者が更新できる状態にするよう依頼済み。対象はDigitalbuilder_GRのみ。CivilCore_GRや他製品の配布設定には触れない。

## 公開用の変更履歴

Digital Billderの新しいログイン画面に対応しました。新着取込で「PDFのみ保存」を選ぶと、台帳に登録せず選択した請求のPDFをZIPに保存できます。複数ページの選択処理、一覧の読み込み、候補の保存を改善し、請求一覧・管理メニュー・新着取込の表示をCivilCore DBに統一しました。

## 署名・公開前の確認

- 機能とロゴは5d415feまで、実機検証記録は7c4c6d7まで反映。本書を含むmainの版番号更新コミットを取得し、対象ソースと作業ツリーを確認する。
- [GR Release Hub](https://gr-release-hub.rinntyu2000.chatgpt.site) のDigitalbuilder用履歴で、コード2.0.6 / 15、Windows 2.0.6-r1 / 15（build 1）がまだ未使用か再確認する。旧サイトの配布物は置換しない。
- [既存鍵の読取確認](UPDATE_HANDOFF_2026-09-30.md)のWindows資格情報ストア照合部分だけを使用する。対象はサービス名 `Digitalbuilder_GR/release-signing`、鍵ID `release-2026-01`。既存鍵の公開鍵がTRUSTED_PUBLIC_KEYSと一致することが必要。鍵がないとビルダーは自動生成するので、未確認時は --public-key-only も実行しない。鍵の転送は不要。
- 実行環境は `python=3.14;platform=win32;arch=amd64;deps=f78b1cf645ef9cc938eae6f7`。このPCでは配布runtimeで一時検査用ZIPの許可対象72ファイル、展開後の照合、合成DB初期化、ロゴとPDF保存モジュールの読込を確認。更新入口テスト12件成功。署名済み更新試験は未実施。

## 残作業

1. [配布手順](UPDATE_GUIDE.md)に従い、既存鍵・互換性を確認した環境で tools/build_release.py に上の変更履歴と版・番号を指定し、新規出力先へ署名する。実行環境の値を強制指定しない。署名・期限・ZIPハッシュ・対象ファイルを検証する。
2. tools/build_windows_distribution.py と tools/build_windows_setup.py でWindows版と軽量Setupを作る。新Hub向けのURLと配布番号を確認し、[前版の検証例](RELEASE_2_0_5_20261006.md)を参照して隔離環境で試験する。
3. 新Hubの既存のDigitalbuilder管理機能で配布物と履歴・導入案内を公開する。管理は所有者限定を維持する。公開後は /api/releases/latest で新しい署名と期限を通常検証し、公開ZIPとSetupのハッシュを照合する。2.0.5の隔離環境から更新・起動・合成台帳の保持、Setupでの初回導入を検証して結果を記録する。実台帳の更新や請求の再取得は不要。
