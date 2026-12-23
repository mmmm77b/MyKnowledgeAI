// 把外部文本当纯文本显示：用于必须拼 HTML 的提示/空状态，避免错误或标签名变成标签。
// 非浏览器环境也导出纯函数，供前端逻辑测试直接调用。
(function (root) {
    function escapeHtml(value) {
        return String(value == null ? "" : value)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }
    // 外链只允许 http/https：避免 javascript:/data: 之类被写进 href
    function safeHttpUrl(value) {
        const text = String(value == null ? "" : value).trim();
        if (!text) return "";
        try {
            const parsed = new URL(text);
            if (parsed.protocol === "http:" || parsed.protocol === "https:") {
                return parsed.href;
            }
        } catch (error) {
            /* 非法 URL → 不生成可点链接 */
        }
        return "";
    }
    if (typeof module !== "undefined" && module.exports) {
        module.exports = { escapeHtml: escapeHtml, safeHttpUrl: safeHttpUrl };
    }
    if (root) root.MKAI_HTML = { escapeHtml: escapeHtml, safeHttpUrl: safeHttpUrl };
})(typeof window !== "undefined" ? window : null);
