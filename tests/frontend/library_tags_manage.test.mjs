import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..", "..");
const html = fs.readFileSync(path.join(ROOT, "frontend", "library.html"), "utf8");
const js = fs.readFileSync(path.join(ROOT, "frontend", "js", "library.js"), "utf8");

test("library.html: 标签管理面板控件与 library.js?v=74", () => {
    assert.match(html, /id="tag-manage-toggle"/);
    assert.match(html, /id="tag-manage-panel"/);
    assert.match(html, /id="tag-old"/);
    assert.match(html, /id="tag-new"/);
    assert.match(html, /id="tag-rename-btn"/);
    assert.match(html, /id="tag-delete"/);
    assert.match(html, /id="tag-delete-btn"/);
    assert.match(html, /id="tag-manage-msg"/);
    assert.match(html, /src="js\/library\.js\?v=74"/);
});

test("library.js: 标签重命名/删除调用后端接口并刷新列表", () => {
    assert.match(js, /function setTagManageMsg\(text, isErr\)/);
    assert.match(js, /async function renameTag\(\)/);
    assert.match(js, /async function deleteTag\(\)/);
    assert.match(js, /fetch\(API \+ "\/tags\/rename", \{/);
    assert.match(js, /body: JSON\.stringify\(\{ old: oldName, new: newName \}\)/);
    assert.match(js, /fetch\(API \+ "\/tags\/delete", \{/);
    assert.match(js, /body: JSON\.stringify\(\{ tag: name \}\)/);
    assert.match(js, /已重命名标签：" \+ data\.old \+ " → " \+ data\.new/);
    assert.match(js, /已删除标签：" \+ data\.tag/);
    assert.match(js, /重命名失败：" \+ error\.message/);
    assert.match(js, /删除失败：" \+ error\.message/);
    assert.match(js, /confirm\("从所有文档移除标签「" \+ name \+ "」？"\)/);
    assert.match(js, /ACTIVE_TAG = newName;/);
    assert.match(js, /ACTIVE_TAG = "";/);
    assert.match(js, /tagManageToggle\.addEventListener\("click"/);
    assert.match(js, /tagRenameBtn\.addEventListener\("click", renameTag\)/);
    assert.match(js, /tagDeleteBtn\.addEventListener\("click", deleteTag\)/);
});
