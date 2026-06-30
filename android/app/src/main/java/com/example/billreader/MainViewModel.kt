package com.example.billreader

import android.graphics.Bitmap
import android.util.Base64
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream

data class ChatMessage(
    val role: String,     // "user" or "assistant"
    val content: String
)

private const val SERVER_URL = "https://billreader.onrender.com"

class MainViewModel : ViewModel() {

    private val httpClient = OkHttpClient()

    private val _chatMessages = MutableStateFlow<List<ChatMessage>>(emptyList())
    val chatMessages: StateFlow<List<ChatMessage>> = _chatMessages.asStateFlow()

    private val _billContext = MutableStateFlow("")
    val billContext: StateFlow<String> = _billContext.asStateFlow()

    private val _status = MutableStateFlow<UiText>(UiText.StringResource(R.string.status_checking_server))
    val status: StateFlow<UiText> = _status.asStateFlow()

    private val _isLoading = MutableStateFlow(false)
    val isLoading: StateFlow<Boolean> = _isLoading.asStateFlow()

    private val _capturedBitmap = MutableStateFlow<Bitmap?>(null)
    val capturedBitmap: StateFlow<Bitmap?> = _capturedBitmap.asStateFlow()

    init {
        checkServerHealth()
    }

    fun updateCapturedBitmap(bitmap: Bitmap?) {
        _capturedBitmap.value = bitmap
    }

    fun checkServerHealth() {
        viewModelScope.launch {
            try {
                val success = withContext(Dispatchers.IO) {
                    val request = Request.Builder().url("$SERVER_URL/health").get().build()
                    val response = httpClient.newCall(request).execute()
                    response.isSuccessful
                }
                if (success) {
                    _status.value = UiText.StringResource(R.string.status_server_connected)
                } else {
                    _status.value = UiText.StringResource(R.string.status_server_error)
                }
            } catch (e: Exception) {
                _status.value = UiText.StringResource(R.string.status_server_unreachable)
            }
        }
    }

    fun sendBillToServer(bitmap: Bitmap) {
        _status.value = UiText.StringResource(R.string.status_reading_bill)
        _isLoading.value = true
        _billContext.value = ""
        _chatMessages.value = emptyList()

        viewModelScope.launch {
            try {
                val base64Image = bitmapToBase64(bitmap)
                val json = JSONObject().apply {
                    put("image_base64", base64Image)
                }

                val responseJson = withContext(Dispatchers.IO) {
                    postJson("$SERVER_URL/read-bill", json.toString())
                }

                if (responseJson.optBoolean("success", false)) {
                    val fields = responseJson.optString("fields", "")
                    val summary = responseJson.optString("summary", "Bill read successfully.")

                    _billContext.value = fields
                    _status.value = UiText.StringResource(R.string.status_bill_read_success)
                    
                    addMessage("assistant", "📋 $summary\n\nAsk me anything about your bill!")
                } else {
                    _status.value = UiText.StringResource(R.string.status_bill_read_fail)
                }

            } catch (e: Exception) {
                _status.value = UiText.StringResource(R.string.error_api_offline, e.message ?: "")
            } finally {
                _isLoading.value = false
            }
        }
    }

    fun handleAskQuestion(question: String) {
        if (question.isBlank()) return

        addMessage("user", question)
        _isLoading.value = true

        viewModelScope.launch {
            try {
                val historyArray = JSONArray()
                _chatMessages.value.forEach { msg ->
                    historyArray.put(JSONObject().apply {
                        put("role", msg.role)
                        put("content", msg.content)
                    })
                }

                val json = JSONObject().apply {
                    put("question", question)
                    put("bill_context", _billContext.value)
                    put("history", historyArray)
                }

                val responseJson = withContext(Dispatchers.IO) {
                    postJson("$SERVER_URL/ask", json.toString())
                }

                if (responseJson.optBoolean("success", false)) {
                    val answer = responseJson.optString("answer", "Sorry, I could not answer that.")
                    addMessage("assistant", answer)
                } else {
                    val error = responseJson.optString("error", "Unknown error")
                    addMessage("assistant", "Sorry, something went wrong: $error")
                }

            } catch (e: Exception) {
                addMessage("assistant", "Connection error. Is api_server.py running?\n${e.message}")
            } finally {
                _isLoading.value = false
            }
        }
    }

    private fun addMessage(role: String, content: String) {
        val current = _chatMessages.value.toMutableList()
        current.add(ChatMessage(role, content))
        _chatMessages.value = current
    }

    private fun bitmapToBase64(bitmap: Bitmap): String {
        val resized = resizeBitmap(bitmap, maxWidth = 1024)
        val stream = ByteArrayOutputStream()
        resized.compress(Bitmap.CompressFormat.JPEG, 85, stream)
        return Base64.encodeToString(stream.toByteArray(), Base64.NO_WRAP)
    }

    private fun resizeBitmap(bitmap: Bitmap, maxWidth: Int): Bitmap {
        if (bitmap.width <= maxWidth) return bitmap
        val ratio = maxWidth.toFloat() / bitmap.width
        val newHeight = (bitmap.height * ratio).toInt()
        return Bitmap.createScaledBitmap(bitmap, maxWidth, newHeight, true)
    }

    private fun postJson(url: String, jsonBody: String): JSONObject {
        val body = jsonBody.toRequestBody("application/json".toMediaType())
        val request = Request.Builder().url(url).post(body).build()
        val response = httpClient.newCall(request).execute()
        val responseText = response.body?.string() ?: "{}"
        return JSONObject(responseText)
    }
}
