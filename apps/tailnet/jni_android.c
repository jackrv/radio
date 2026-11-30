//go:build android

#include <jni.h>
#include "bridge.h"

extern void radio345_tailnet_android_network(char *snapshot);

static jstring java_string(JNIEnv *env, char *value) {
    if (!value) return NULL;
    jstring result = (*env)->NewStringUTF(env, value);
    free(value);
    return result;
}

JNIEXPORT jstring JNICALL Java_ua_radio345_EmbeddedTailscale_nativeStart(
    JNIEnv *env, jobject instance, jstring directory, jstring receiver, jstring auth_key) {
    const char *directory_path = (*env)->GetStringUTFChars(env, directory, NULL);
    if (!directory_path) return NULL;
    const char *receiver_url = (*env)->GetStringUTFChars(env, receiver, NULL);
    char *address = NULL;
    if (receiver_url) {
        if (!auth_key) {
            address = radio345_tailnet_start((char *)directory_path, (char *)receiver_url);
        } else {
            const char *key = (*env)->GetStringUTFChars(env, auth_key, NULL);
            if (key) {
                address = radio345_tailnet_start_with_auth((char *)directory_path, (char *)receiver_url, (char *)key);
                (*env)->ReleaseStringUTFChars(env, auth_key, key);
            }
        }
        (*env)->ReleaseStringUTFChars(env, receiver, receiver_url);
    }
    (*env)->ReleaseStringUTFChars(env, directory, directory_path);
    return java_string(env, address);
}

JNIEXPORT jstring JNICALL Java_ua_radio345_EmbeddedTailscale_nativeStatus(JNIEnv *env, jobject instance) {
    return java_string(env, radio345_tailnet_status());
}

JNIEXPORT void JNICALL Java_ua_radio345_EmbeddedTailscale_nativeStop(JNIEnv *env, jobject instance) {
    radio345_tailnet_stop();
}

JNIEXPORT void JNICALL Java_ua_radio345_EmbeddedTailscale_nativeNetwork(
    JNIEnv *env, jobject instance, jstring snapshot) {
    const char *value = (*env)->GetStringUTFChars(env, snapshot, NULL);
    if (!value) return;
    radio345_tailnet_android_network((char *)value);
    (*env)->ReleaseStringUTFChars(env, snapshot, value);
}
