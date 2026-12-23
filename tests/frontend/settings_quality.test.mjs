import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.resolve(import.meta.dirname, "..", "..");
const settingsJs = fs.readFileSync(path.join(ROOT, "frontend", "js", "settings.js"), "utf8");
const settingsHtml = fs.readFileSync(path.join(ROOT, "frontend", "settings.html"), "utf8");

test("settings: 收录质量卡片读取 /metrics/quality 并展示四类指标", () => {
    assert.match(settingsJs, /收录质量与抓取健康/);
    assert.match(settingsJs, /GET \/metrics\/quality/);
    assert.match(settingsJs, /fetch\(API \+ "\/metrics\/quality"\)/);
    assert.match(settingsJs, /loadQuality/);
    assert.match(settingsJs, /qualityCard/);
    assert.match(settingsJs, /qualityBtn\.textContent = "刷新质量指标"/);
    assert.match(settingsJs, /最近抓取：成功/);
    assert.match(settingsJs, /失败/);
    assert.match(settingsJs, /正文长度分布/);
    assert.match(settingsJs, /重复率/);
    assert.match(settingsJs, /噪音率/);
    assert.match(settingsJs, /length_distribution/);
    assert.match(settingsJs, /duplicate_rate/);
    assert.match(settingsJs, /noise_rate/);
    assert.match(settingsJs, /质量指标读取失败/);
});

test("settings: 质量问题卡片挂在系统 tab，脚本版本升级到 v50", () => {
    assert.match(settingsJs, /sys\.appendChild\(qualityCard\)/);
    assert.match(settingsJs, /loadQuality\(\);/);
    assert.match(settingsHtml, /<script src="js\/settings\.js\?v=52"><\/script>/);
});
