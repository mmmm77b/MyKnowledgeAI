// 问答来源 → 知识库原文档的链接工具（纯函数，可在 Node 中单测）。
(function (root) {
    "use strict";

    // 只接受正整数文档 ID，避免把空值/异常值拼进 URL。
    function documentId(value) {
        var id = Number(value);
        return Number.isInteger(id) && id > 0 ? id : null;
    }

    // 返回带 ?doc=<id> 的文库链接；ID 无效返回 null。
    function documentUrl(value) {
        var id = documentId(value);
        return id === null ? null : "library.html?doc=" + id;
    }

    // 从 location.search 读取 ?doc=；无效/缺失返回 null。
    function documentIdFromSearch(search) {
        try {
            return documentId(new URLSearchParams(search || "").get("doc"));
        } catch (e) {
            return null;
        }
    }

    var api = { documentId: documentId, documentUrl: documentUrl, documentIdFromSearch: documentIdFromSearch };
    if (typeof module !== "undefined" && module.exports) module.exports = api;
    if (root) root.MKAISourceLinks = api;
})(typeof window !== "undefined" ? window : null);
