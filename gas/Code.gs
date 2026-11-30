/**
 * ヒアリング補助ツール → Google スプレッドシート作成（ウェブアプリ）
 *
 * 公開手順: デプロイ → 新しいデプロイ → 種類「ウェブアプリ」
 *   次のユーザーとして実行: 自分 ／ アクセスできるユーザー: 全員
 * コードを更新したとき: デプロイ → デプロイを管理 → 鉛筆 → バージョン「新バージョン」→ デプロイ（URLは変わらない）
 */
const SECRET = 'wm2LB2rg26WFs69SeMh61Gyuc3ZJU-Za';  // config.json の gas_secret と同じ値
const FOLDER_ID = '';  // 出力先フォルダのID（空ならマイドライブ直下）
const VERSION = 2;     // アプリ側の GAS_VERSION と合わせる

function doPost(e) {
  try {
    const req = JSON.parse(e.postData.contents);
    if (req.secret !== SECRET) return out_({ ok: false, error: '合言葉が一致しません' });
    if (!req.sheets) return out_({ ok: false, error: 'アプリとApps Scriptの版が合っていません' });
    const ss = SpreadsheetApp.create(req.title);
    req.sheets.forEach(function (spec, i) {
      const sh = i === 0 ? ss.getSheets()[0].setName(spec.name) : ss.insertSheet(spec.name);
      render_(sh, spec);
    });
    ss.setActiveSheet(ss.getSheets()[0]);
    const file = DriveApp.getFileById(ss.getId());
    if (FOLDER_ID) file.moveTo(DriveApp.getFolderById(FOLDER_ID));
    // リンクを知っている全員が閲覧できるようにする（Google アカウント不要）
    file.setSharing(DriveApp.Access.ANYONE_WITH_LINK, DriveApp.Permission.VIEW);
    return out_({ ok: true, url: ss.getUrl() });
  } catch (err) {
    return out_({ ok: false, error: String(err) });
  }
}

/** 初回・権限エラー時に、エディタで一度だけ実行して権限を許可する。 */
function authorize() {
  const t = SpreadsheetApp.create('権限確認（自動で削除）');
  DriveApp.getFileById(t.getId()).setTrashed(true);
  if (FOLDER_ID) DriveApp.getFolderById(FOLDER_ID).getName();
  Logger.log('権限OK');
}

function doGet() {
  return out_({ ok: true, ping: 'assist_hearing', version: VERSION });
}

/**
 * spec: {name, rows:[[...]], widths:[px], header:[行], sections:[行], titleRow:行, checkboxCol:列, freeze:行数, links:[{r,c,url}]}
 * 行・列は 0 始まり。
 */
function render_(sh, spec) {
  const rows = spec.rows;
  const nCols = spec.widths.length;
  const all = sh.getRange(1, 1, rows.length, nCols);
  all.setNumberFormat('@').setValues(rows).setWrap(true).setVerticalAlignment('top').setFontSize(10);
  spec.widths.forEach(function (w, i) { sh.setColumnWidth(i + 1, w); });

  if (spec.titleRow !== undefined) {
    sh.getRange(spec.titleRow + 1, 1, 1, nCols).merge().setFontSize(14).setFontWeight('bold').setWrap(false);
  }
  (spec.notes || []).forEach(function (r) {
    sh.getRange(r + 1, 1, 1, nCols).merge().setFontColor('#555555').setFontSize(9);
  });
  (spec.sections || []).forEach(function (r) {
    sh.getRange(r + 1, 1, 1, nCols).merge().setBackground('#1a5276').setFontColor('#ffffff').setFontWeight('bold');
  });
  (spec.header || []).forEach(function (r) {
    sh.getRange(r + 1, 1, 1, nCols).setBackground('#d6eaf8').setFontWeight('bold');
  });
  (spec.keyRows || []).forEach(function (r) {
    sh.getRange(r + 1, 1).setBackground('#f2f3f4').setFontWeight('bold');
    if (nCols > 2) sh.getRange(r + 1, 2, 1, nCols - 1).merge();
  });
  (spec.links || []).forEach(function (l) {
    const cell = sh.getRange(l.r + 1, l.c + 1);
    cell.setRichTextValue(SpreadsheetApp.newRichTextValue().setText(cell.getValue()).setLinkUrl(l.url).build());
  });
  if (spec.checkboxCol !== undefined && spec.checkboxRows) {
    spec.checkboxRows.forEach(function (r) {
      sh.getRange(r + 1, spec.checkboxCol + 1).setNumberFormat('General').setValue(false)
        .insertCheckboxes().setHorizontalAlignment('center');
    });
  }
  if (spec.freeze) sh.setFrozenRows(spec.freeze);
  const max = sh.getMaxColumns();
  if (max > nCols) sh.deleteColumns(nCols + 1, max - nCols);
}

function out_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
