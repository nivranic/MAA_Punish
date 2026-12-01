package com.aliothmoon.maafw.update

import com.aliothmoon.maafw.MaaDispatchers
import com.aliothmoon.maafw.constant.AppPaths
import com.aliothmoon.maafw.constant.MiscConstants
import com.aliothmoon.maafw.util.HttpClientHelper
import io.mockk.every
import io.mockk.mockkObject
import io.mockk.unmockkObject
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.test.UnconfinedTestDispatcher
import kotlinx.coroutines.test.runTest
import okhttp3.Interceptor
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Protocol
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.After
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.security.MessageDigest

/**
 * 开关打开后，下载器发出的请求地址必须整体换成 gh-proxy 前缀，其余（UA、摘要校验）不变。
 *
 * 真机侧暂无更高版本可下，先用这条 JVM 单测把「开关 → 实际请求」这段接通，
 * 真机端到端等 CI 出新版本再补。
 */
@OptIn(ExperimentalCoroutinesApi::class)
class GhProxyDownloaderTest {

    @get:Rule
    val temp = TemporaryFolder()

    private val dispatcher = UnconfinedTestDispatcher()

    @Before
    fun mockDispatchers() {
        mockkObject(MaaDispatchers, AppPaths)
        every { MaaDispatchers.IO } returns dispatcher
        every { AppPaths.UPDATES_CACHE_DIR } returns temp.newFolder("updates")
    }

    @After
    fun unmockDispatchers() {
        unmockkObject(MaaDispatchers, AppPaths)
    }

    @Test
    fun `proxy flag rewrites the release download url`() = runTest(dispatcher) {
        val bytes = "proxied-apk".toByteArray()
        val requests = mutableListOf<okhttp3.Request>()
        val downloader = OkHttpUpdateDownloader(helper(bytes, requests)) { true }

        val result = downloader.download(update(bytes))

        val downloaded = result as UpdateDownloadResult.Downloaded
        assertArrayEquals(bytes, downloaded.update.file.readBytes())
        assertEquals(
            "https://gh-proxy.com/https://github.com/nivranic/MAA_Punish/releases/download/mine-v3.12.13-iqoo.2513/a.apk",
            requests.single().url.toString(),
        )
        assertEquals(MiscConstants.BROWSER_UA, requests.single().header("User-Agent"))
    }

    @Test
    fun `proxy flag off keeps the original url`() = runTest(dispatcher) {
        val bytes = "direct-apk".toByteArray()
        val requests = mutableListOf<okhttp3.Request>()
        val downloader = OkHttpUpdateDownloader(helper(bytes, requests))

        val result = downloader.download(update(bytes))

        assertTrue(result is UpdateDownloadResult.Downloaded)
        assertEquals(RELEASE_URL, requests.single().url.toString())
    }

    private fun update(bytes: ByteArray) = ResolvedUpdate(
        source = UpdateSource.GITHUB,
        version = "3.12.13-iqoo.2513",
        downloadUrl = RELEASE_URL,
        sha256 = "sha256:" + sha256(bytes),
    )

    private fun helper(bytes: ByteArray, requests: MutableList<okhttp3.Request>): HttpClientHelper {
        val client = OkHttpClient.Builder()
            .addInterceptor(
                Interceptor { chain ->
                    requests += chain.request()
                    Response.Builder()
                        .request(chain.request())
                        .protocol(Protocol.HTTP_2)
                        .code(200)
                        .message("ok")
                        .body(bytes.toResponseBody(APK_MEDIA_TYPE))
                        .build()
                },
            )
            .build()
        return HttpClientHelper(client)
    }

    private fun sha256(value: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(value)
            .joinToString("") { byte -> String.format("%02x", byte) }

    private companion object {
        const val RELEASE_URL =
            "https://github.com/nivranic/MAA_Punish/releases/download/mine-v3.12.13-iqoo.2513/a.apk"
        val APK_MEDIA_TYPE = "application/vnd.android.package-archive".toMediaType()
    }
}
