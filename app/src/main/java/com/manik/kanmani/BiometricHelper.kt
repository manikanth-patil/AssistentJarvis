package com.manik.kanmani

import android.app.KeyguardManager
import android.content.Context
import android.content.Intent
import android.hardware.biometrics.BiometricManager
import android.hardware.biometrics.BiometricPrompt
import android.os.Build
import android.os.CancellationSignal
import androidx.core.content.ContextCompat

object BiometricHelper {

    fun isDeviceSecured(context: Context): Boolean {
        val km = context.getSystemService(Context.KEYGUARD_SERVICE) as? KeyguardManager ?: return false
        return km.isDeviceSecure
    }

    /**
     * Prompts the user for device biometric (fingerprint/face) or device PIN/pattern/password.
     * On API 24-28, uses [legacyCredentialLauncher] via [KeyguardManager.createConfirmDeviceCredentialIntent].
     */
    fun authenticate(
        context: Context,
        title: String,
        subtitle: String,
        legacyCredentialLauncher: ((Intent) -> Unit)? = null,
        onSuccess: () -> Unit,
        onFailure: (String) -> Unit
    ) {
        if (!isDeviceSecured(context)) {
            onFailure("Device lock screen (PIN, pattern, or biometric) is not configured.")
            return
        }

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            try {
                val builder = BiometricPrompt.Builder(context)
                    .setTitle(title)
                    .setSubtitle(subtitle)

                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    builder.setAllowedAuthenticators(
                        BiometricManager.Authenticators.BIOMETRIC_STRONG or
                            BiometricManager.Authenticators.BIOMETRIC_WEAK or
                            BiometricManager.Authenticators.DEVICE_CREDENTIAL
                    )
                } else {
                    @Suppress("DEPRECATION")
                    builder.setDeviceCredentialAllowed(true)
                }

                val executor = ContextCompat.getMainExecutor(context)
                val cancellationSignal = CancellationSignal()
                builder.build().authenticate(
                    cancellationSignal,
                    executor,
                    object : BiometricPrompt.AuthenticationCallback() {
                        override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult?) {
                            onSuccess()
                        }

                        override fun onAuthenticationError(errorCode: Int, errString: CharSequence?) {
                            onFailure(errString?.toString() ?: "Authentication canceled.")
                        }

                        override fun onAuthenticationFailed() {
                            // Keep prompt open for retry; system shows feedback.
                        }
                    }
                )
            } catch (e: Exception) {
                onFailure("Biometric authentication unavailable: ${e.localizedMessage}")
            }
        } else {
            val km = context.getSystemService(Context.KEYGUARD_SERVICE) as? KeyguardManager
            @Suppress("DEPRECATION")
            val intent = km?.createConfirmDeviceCredentialIntent(title, subtitle)
            if (intent != null && legacyCredentialLauncher != null) {
                legacyCredentialLauncher(intent)
            } else {
                onFailure("Device credential confirmation is unavailable on this Android version.")
            }
        }
    }
}
