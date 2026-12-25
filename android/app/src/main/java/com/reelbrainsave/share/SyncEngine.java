package com.reelbrainsave.share;

import android.app.job.JobInfo;
import android.app.job.JobScheduler;
import android.content.ComponentName;
import android.content.Context;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.net.ConnectException;
import java.net.SocketTimeoutException;
import java.net.UnknownHostException;
import java.util.List;

/** Posts queued links to Supabase or the laptop; failed network calls stay queued for retry. */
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
        Server server = QueueStore.getServer(context);
        if (server == null) {
            result.remaining = pending.size();
            result.error = "No connection set";
            return result;
        }
        for (QueueStore.LinkItem item : pending) {
            try {
                String body = server.cloud
                        ? new JSONObject().put("p_url", LinkParser.normalizeUrl(item.url)).toString()
                        : new JSONObject().put("url", item.url).toString();
                Server.Response response = server.request(server.cloud ? "/rest/v1/rpc/add_reel" : "/api/reels", body);
                if (response.ok()) {
                    QueueStore.removePending(context, item.url);
                    QueueStore.addHistory(context, item.url, true, "Queued on ReelBrainSave");
                    result.sent++;
                } else if (response.code == 400 || response.code == 422) {
                    String detail = errorDetail(response);
                    QueueStore.removePending(context, item.url);
                    QueueStore.addHistory(context, item.url, false, detail);
                    result.rejected++;
                    result.error = detail;
                } else {
                    // Only a bad link is dropped; a wrong key or address must not lose the queue.
                    result.error = errorDetail(response);
                    break;
                }
            } catch (IOException | JSONException exc) {
                result.error = friendlyError(exc);
                break;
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

    static String errorDetail(Server.Response response) {
        if (response.code == 401 || response.code == 403) {
            return "Connection code not accepted";
        }
        String body = response.body.trim();
        String detail = "";
        if (body.startsWith("{")) {
            try {
                JSONObject json = new JSONObject(body);
                detail = json.optString("detail", json.optString("message", ""));
            } catch (JSONException ignored) {
                detail = "";
            }
        }
        if (detail.isEmpty()) {
            detail = body;
        }
        if (detail.isEmpty()) {
            detail = "HTTP " + response.code;
        }
        detail = detail.replaceAll("\\s+", " ").trim();
        return detail.length() > 160 ? detail.substring(0, 157) + "..." : detail;
    }

    static String friendlyError(Exception exc) {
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
