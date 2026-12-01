package com.aliothmoon.maafw.update

import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * gh-proxy 前缀规则的边界：只碰 github.com 的发布地址，其它主机一律原样。
 *
 * 真机实测（2026-12-01，iQOO 16）：`https://gh-proxy.com/https://github.com/<repo>/releases/download/...`
 * 返回 206 且 64 KiB 用时 0.93 s；同一前缀套在 `nivranic.github.io`（Pages 清单）上返回 404，
 * 所以清单不能走这个代理。
 */
class GhProxyTest {

    @Test
    fun `release download url is prefixed`() {
        val url = "https://github.com/nivranic/MAA_Punish/releases/download/mine-v3.12.13-iqoo.2513/MPA-android-iqoo16-v3.12.13-iqoo.2513.apk"

        assertEquals(
            "https://gh-proxy.com/$url",
            ghProxyUrl(url),
        )
    }

    @Test
    fun `pages manifest is untouched`() {
        val url = IQOO16_MANIFEST_URL

        assertEquals(url, ghProxyUrl(url))
    }

    @Test
    fun `other hosts are untouched`() {
        for (url in listOf(
            "https://mirrorchyan.com/api/resources/x/download",
            "https://objects.githubusercontent.com/asset",
            "http://github.com/nivranic/MAA_Punish",
            "https://github.com.evil.example/x.apk",
        )) {
            assertEquals(url, ghProxyUrl(url))
        }
    }

    @Test
    fun `already prefixed url is not doubled`() {
        val prefixed = "https://gh-proxy.com/https://github.com/nivranic/MAA_Punish/releases/download/x/a.apk"

        assertEquals(prefixed, ghProxyUrl(prefixed))
    }
}
