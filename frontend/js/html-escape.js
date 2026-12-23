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
    if (typeof module !== "undefined" && module.exports) module.exports = { escapeHtml: escapeHtml };
    if (root) root.MKAI_HTML = { escapeHtml: escapeHtml };
})(typeof window !== "undefined" ? window : null);
