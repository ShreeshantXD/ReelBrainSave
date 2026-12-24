package com.reelbrainsave.share;

import android.app.job.JobInfo;
import android.app.job.JobScheduler;
import android.content.ComponentName;
import android.content.Context;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.ConnectException;
import java.net.HttpURLConnection;
import java.net.SocketTimeoutException;
import java.net.URL;
import java.net.UnknownHostException;
import java.nio.charset.StandardCharsets;
import java.util.List;

/** Posts queued links to the ReelBrainSave server; failed network calls stay queued for retry. */
public final class SyncEngine {
    private static final int JOB_ID = 4201;
    private static final long PERIOD_MS = 15 * 60 * 1000L;
    private static final long FLEX_MS = 5 * 60 * 1000L;

    private SyncEngine() {}

    public static final class Result {
        public int sent;
        public int rejected;
        public int remaining;
        public String error;
    }

    public static Result syncNow(Context context) {
        Result result = new Result();
        List<QueueStore.LinkItem> pending = QueueStore.getPending(context);
        if (pending.isEmpty()) {
            return result;
        }
        String server = QueueStore.getServerUrl(context);
        if (server.isEmpty()) {
            result.remaining = pending.size();
            result.error = "No server address set";
            return result;
        }
        for (QueueStore.LinkItem item : pending) {
            HttpURLConnection connection = null;
            try {
                URL endpoint = new URL(server + "/api/reels");
                connection = (HttpURLConnection) endpoint.openConnection();
                connection.setConnectTimeout(4000);
                connection.setReadTimeout(15000);
                connection.setRequestMethod("POST");
                connection.setDoOutput(true);
                connection.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                connection.setRequestProperty("Accept", "application/json");
                byte[] body = new JSONObject().put("url", item.url).toString().getBytes(StandardCharsets.UTF_8);
                connection.setFixedLengthStreamingMode(body.length);
                try (OutputStream output = connection.getOutputStream()) {
                    output.write(body);
                }
                int code = connection.getResponseCode();
                String response = readBody(code >= 400 ? connection.getErrorStream() : connection.getInputStream());
                if (code >= 200 && code < 300) {
                    QueueStore.removePending(context, item.url);
                    QueueStore.addHistory(context, item.url, true, "Queued on ReelBrainSave");
                    result.sent++;
                } else if (code >= 400 && code < 500) {
                    String detail = errorDetail(response, code);
                    QueueStore.removePending(context, item.url);
                    QueueStore.addHistory(context, item.url, false, detail);
                    result.rejected++;
                    result.error = detail;
                } else {
                    result.error = "Server error " + code;
                    break;
                }
            } catch (IOException | JSONException exc) {
                result.error = friendlyError(exc);
                break;
            } finally {
                if (connection != null) {
                    connection.disconnect();
                }
            }
        }
        result.remaining = QueueStore.getPending(context).size();
        return result;
    }

    public static void schedule(Context context) {
        if (QueueStore.getPending(context).isEmpty()) {
            cancel(context);
            return;
        }
        JobScheduler scheduler = (JobScheduler) context.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        if (scheduler == null || scheduler.getPendingJob(JOB_ID) != null) {
            return;
        }
        JobInfo job = new JobInfo.Builder(JOB_ID, new ComponentName(context, SyncJobService.class))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPeriodic(PERIOD_MS, FLEX_MS)
                .setPersisted(true)
                .build();
        scheduler.schedule(job);
    }

    public static void cancel(Context context) {
        JobScheduler scheduler = (JobScheduler) context.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        if (scheduler != null) {
            scheduler.cancel(JOB_ID);
        }
    }

    private static String readBody(InputStream stream) {
        if (stream == null) {
            return "";
        }
        try (InputStream input = stream; ByteArrayOutputStream output = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[1024];
            int total = 0;
            int read;
            while (total < 4096 && (read = input.read(buffer)) != -1) {
                output.write(buffer, 0, read);
                total += read;
            }
            return output.toString(StandardCharsets.UTF_8.name());
        } catch (IOException exc) {
            return "";
        }
    }

    private static String errorDetail(String body, int code) {
        String detail = "";
        if (body != null && body.trim().startsWith("{")) {
            try {
                detail = new JSONObject(body).optString("detail", "");
            } catch (JSONException ignored) {
                detail = "";
            }
        }
        if (detail.isEmpty()) {
            detail = body == null ? "" : body.trim();
        }
        if (detail.isEmpty()) {
            detail = "HTTP " + code;
        }
        detail = detail.replaceAll("\\s+", " ").trim();
        return detail.length() > 160 ? detail.substring(0, 157) + "..." : detail;
    }

    private static String friendlyError(Exception exc) {
        if (exc instanceof SocketTimeoutException) {
            return "Connection timed out";
        }
        if (exc instanceof ConnectException) {
            return "Could not connect";
        }
        if (exc instanceof UnknownHostException) {
            return "Server address not found";
        }
        String message = exc.getMessage();
        return message == null || message.isEmpty() ? "Network error" : message;
    }
}
