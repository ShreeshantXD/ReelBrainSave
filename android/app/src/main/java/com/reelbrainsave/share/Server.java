package com.reelbrainsave.share;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;

/** Where notes live: a Supabase project (from a connection code) or the laptop on the same Wi-Fi. */
public final class Server {
    private static final String CODE_PREFIX = "reelbrainsave:";

    public final String base;
    public final boolean cloud;
    private final String anonKey;
    private final String phoneKey;

    private Server(String base, String anonKey, String phoneKey) {
        this.base = base;
        this.cloud = anonKey != null;
        this.anonKey = anonKey;
        this.phoneKey = phoneKey;
    }

    public static final class Response {
        public final int code;
        public final String body;

        Response(int code, String body) {
            this.code = code;
            this.body = body;
        }

        public boolean ok() {
            return code >= 200 && code < 300;
        }
    }

    /** Accepts "reelbrainsave:url|anonKey|phoneKey" or a plain http(s) address; null when invalid. */
    public static Server parse(String raw) {
        if (raw == null) {
            return null;
        }
        String text = raw.replaceAll("\\s+", ""); // chat apps wrap long codes
        if (!text.startsWith(CODE_PREFIX)) {
            String lan = LinkParser.normalizeServerUrl(raw);
            return lan == null ? null : new Server(lan, null, null);
        }
        String[] parts = text.substring(CODE_PREFIX.length()).split("\\|", -1);
        String url = LinkParser.normalizeServerUrl(parts[0]);
        if (parts.length != 3 || url == null || !url.startsWith("https://")
                || parts[1].isEmpty() || parts[2].isEmpty()) {
            return null;
        }
        return new Server(url, parts[1], parts[2]);
    }

    /** The text to store; parse() turns it back into the same server. */
    public String encode() {
        return cloud ? CODE_PREFIX + base + "|" + anonKey + "|" + phoneKey : base;
    }

    /** Sends JSON when body is not null. Never call this on the main thread. */
    public Response request(String path, String body) throws IOException {
        HttpURLConnection connection = (HttpURLConnection) new URL(base + path).openConnection();
        try {
            connection.setConnectTimeout(cloud ? 10000 : 4000);
            connection.setReadTimeout(15000);
            connection.setRequestProperty("Accept", "application/json");
            if (cloud) {
                connection.setRequestProperty("apikey", anonKey);
                connection.setRequestProperty("Authorization", "Bearer " + anonKey);
                connection.setRequestProperty("x-phone-key", phoneKey);
            }
            if (body != null) {
                byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
                connection.setRequestMethod("POST");
                connection.setDoOutput(true);
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                connection.setFixedLengthStreamingMode(bytes.length);
                try (OutputStream output = connection.getOutputStream()) {
                    output.write(bytes);
                }
            }
            int code = connection.getResponseCode();
            InputStream stream = code >= 400 ? connection.getErrorStream() : connection.getInputStream();
            return new Response(code, stream == null ? "" : new String(readAll(stream), StandardCharsets.UTF_8));
        } finally {
            connection.disconnect();
        }
    }

    static byte[] readAll(InputStream stream) throws IOException {
        try (InputStream input = stream; ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[8192];
            int read;
            while ((read = input.read(buffer)) != -1) {
                output.write(buffer, 0, read);
            }
            return output.toByteArray();
        }
    }
}
