import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.HashMap;
import java.util.Map;
import java.util.concurrent.Executors;
import java.io.IOException;
import java.io.OutputStream;
import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

/**
 * A single-process, in-memory demonstration using only synthetic request IDs.
 * Only loopback, no user accounts, payments or persistent storage.
 */
public final class SeatDemo {
    private static final class Event {
        String active;
        int version;
        int nextId;
        final Map<String, Integer> receipts = new HashMap<>();

        private String state(String code, int id) {
            return "{\"code\":\"" + code + "\",\"receipt\":" + id +
                ",\"remaining\":" + (active == null ? 1 : 0) +
                ",\"version\":" + version + "}";
        }

        synchronized String apply(String op, String request) {
            Integer prior = receipts.get(request);
            boolean owns = request.equals(active);
            switch (op) {
                case "/reserve":
                    if (prior != null) return state(owns ? "confirmed" : "cancelled", prior);
                    if (active != null) return state("full", 0);
                    active = request;
                    receipts.put(request, ++nextId);
                    version++;
                    return state("confirmed", nextId);
                case "/cancel":
                    if (prior == null) return state("unknown", 0);
                    if (owns) {
                        active = null;
                        version++;
                    }
                    return state("cancelled", prior);
                case "/lookup":
                    if (prior == null) return state(active == null ? "open" : "full", 0);
                    return state(owns ? "confirmed" : "cancelled", prior);
                default:
                    return state("unexpected", 0);
            }
        }
    }

    private static final Event[] EVENTS = new Event[100];
    static {
        for (int i = 0; i < EVENTS.length; i++) EVENTS[i] = new Event();
    }

    private static void handle(HttpExchange x) throws IOException {
        String event = x.getRequestHeaders().getFirst("X-Demo-Event");
        String token = x.getRequestHeaders().getFirst("X-Demo-Request");
        String op = x.getRequestURI().getPath();
        if (!"POST".equals(x.getRequestMethod()) || token == null ||
            !token.matches("[a-z0-9-]{1,30}") || event == null ||
            !event.matches("[0-9]{1,2}") || !op.matches("/(reserve|cancel|lookup)")) {
            x.sendResponseHeaders(400, -1);
            x.close();
            return;
        }
        byte[] body = EVENTS[Integer.parseInt(event)].apply(op, token)
            .getBytes(StandardCharsets.UTF_8);
        x.getResponseHeaders().set("Content-Type", "application/json; charset=UTF-8");
        x.getResponseHeaders().set("Cache-Control", "no-store");
        x.sendResponseHeaders(200, body.length);
        try (OutputStream os = x.getResponseBody()) {
            os.write(body);
        } finally {
            x.close();
        }
    }

    public static void main(String[] args) throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 64);
        server.createContext("/", SeatDemo::handle);
        server.setExecutor(Executors.newFixedThreadPool(10));
        server.start();
        System.out.println(server.getAddress().getPort());
    }
}
