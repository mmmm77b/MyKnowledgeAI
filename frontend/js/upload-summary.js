// 批量上传结果汇总文案（纯函数，可在 node:vm 中单测）
(function (root) {
    function names(items) {
        return (items || []).map(function (item) {
            return item && item.name ? String(item.name) : "";
        }).filter(Boolean);
    }

    function formatUploadSummary(summary) {
        const s = summary || {};
        const success = s.success || [];
        const duplicate = s.duplicate || [];
        const failed = s.failed || [];
        const total = s.total != null
            ? Number(s.total)
            : success.length + duplicate.length + failed.length;
        if (total === 1) {
            if (success.length === 1) return "已上传：" + (success[0].name || "");
            if (duplicate.length === 1) {
                const item = duplicate[0];
                return "重复内容，已跳过（" + (item.title || item.name || "") + "）";
            }
            if (failed.length === 1) {
                return "上传失败：" + (failed[0].error || failed[0].name || "未知错误");
            }
        }
        let text = "批量上传完成：共 " + total + " 篇 · 成功 " + success.length +
            " 篇 · 重复跳过 " + duplicate.length + " 篇 · 失败 " + failed.length + " 篇";
        const okNames = names(success);
        if (okNames.length) text += "；成功：" + okNames.join("、");
        const dupNames = names(duplicate);
        if (dupNames.length) text += "；重复：" + dupNames.join("、");
        if (failed.length) {
            text += "；失败：" + failed.map(function (item) {
                const name = item && item.name ? item.name + "：" : "";
                return name + ((item && item.error) || "未知错误");
            }).join("、");
        }
        return text;
    }

    const api = { formatUploadSummary: formatUploadSummary };
    if (typeof module !== "undefined" && module.exports) module.exports = api;
    root.MKAI_UPLOAD = api;
})(typeof window !== "undefined" ? window : globalThis);
