package com.aliothmoon.maafw.update

/**
 * GitHub 下载加速前缀：`https://gh-proxy.com/<原始地址>`
 *
 * 2026-12-01 真机实测（iQOO 16 / 3.12.13-iqoo.2517 上一版）：
 * - `https://gh-proxy.com/https://github.com/nivranic/MAA_Punish/releases/download/...`
 *   → `206 Partial Content`，64 KiB 用时 0.93 s；
 * - `https://gh-proxy.com/https://github.com/.../releases.atom` → `200`；
 * - `https://gh-proxy.com/https://nivranic.github.io/...`（Pages 清单）→ `404`，
 *   gh-proxy 只代理 github.com 的仓库地址，不代理 Pages。
 *
 * 所以本代理只用于发布产物下载，版本清单仍走 [IQOO16_MANIFEST_URL] 直连。
 */
internal const val GH_PROXY_PREFIX = "https://gh-proxy.com/"

/** 只有 github.com 的地址加前缀；其它主机（Pages、Mirror酱、自建源）原样返回。 */
internal fun ghProxyUrl(url: String): String =
    if (url.startsWith(GH_PROXY_HOST_PREFIX)) GH_PROXY_PREFIX + url else url

private const val GH_PROXY_HOST_PREFIX = "https://github.com/"
