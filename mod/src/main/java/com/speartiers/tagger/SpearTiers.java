package com.speartiers.tagger;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import net.fabricmc.api.ClientModInitializer;
import net.minecraft.ChatFormatting;
import net.minecraft.network.chat.Component;
import net.minecraft.network.chat.MutableComponent;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

import java.io.InputStream;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.*;

public class SpearTiers implements ClientModInitializer {
    public static final Logger LOGGER = LoggerFactory.getLogger("speartiers");
    public static final List<String> MODES = List.of("spearmace", "cartspear", "lightspeedmace");
    private static final List<String> ORDER = List.of("LT5", "HT5", "LT4", "HT4", "LT3", "HT3", "LT2", "HT2", "LT1", "HT1");
    private static final long REFRESH_MS = 2 * 60 * 1000;

    public record Entry(String name, Map<String, String> tiers, Set<String> retired) {}

    public static Config config = new Config();
    private static volatile Map<String, Entry> byUuid = Map.of();
    private static volatile Map<String, Entry> byName = Map.of();
    private static volatile long lastFetch = 0;
    private static final HttpClient HTTP = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(10)).build();
    private static String dataUrl = "";
    private static volatile String status = "Loading tiers...";

    public static String status() {
        return status;
    }

    @Override
    public void onInitializeClient() {
        config = Config.load();
        try (InputStream in = SpearTiers.class.getResourceAsStream("/speartiers-url.txt")) {
            dataUrl = new String(Objects.requireNonNull(in).readAllBytes(), StandardCharsets.UTF_8).trim();
        } catch (Exception e) {
            LOGGER.error("No data address in the mod", e);
        }
        refresh();
    }

    /** Downloads the tiers in the background. */
    public static void refresh() {
        lastFetch = System.currentTimeMillis();
        if (dataUrl.isEmpty()) return;
        HttpRequest request = HttpRequest.newBuilder(URI.create(dataUrl + "?t=" + lastFetch / 60000))
                .timeout(Duration.ofSeconds(10)).GET().build();
        HTTP.sendAsync(request, HttpResponse.BodyHandlers.ofString())
                .thenAccept(response -> {
                    if (response.statusCode() == 200) {
                        parse(response.body());
                        status = "Loaded " + byUuid.size() + " tested players";
                    } else {
                        status = "Website error " + response.statusCode();
                    }
                })
                .exceptionally(e -> {
                    LOGGER.warn("Could not download tiers", e);
                    status = "Could not load the tiers";
                    return null;
                });
    }

    private static void parse(String json) {
        Map<String, Entry> uuids = new HashMap<>();
        Map<String, Entry> names = new HashMap<>();
        for (JsonElement element : JsonParser.parseString(json).getAsJsonObject().getAsJsonArray("players")) {
            JsonObject p = element.getAsJsonObject();
            Map<String, String> tiers = new HashMap<>();
            p.getAsJsonObject("tiers").entrySet().forEach(e -> tiers.put(e.getKey(), e.getValue().getAsString()));
            Set<String> retired = new HashSet<>();
            if (p.has("retired")) p.getAsJsonArray("retired").forEach(e -> retired.add(e.getAsString()));
            Entry entry = new Entry(p.get("name").getAsString(), tiers, retired);
            uuids.put(p.get("uuid").getAsString().replace("-", ""), entry);
            names.put(entry.name().toLowerCase(Locale.ROOT), entry);
        }
        byUuid = uuids;
        byName = names;
    }

    public static Entry find(UUID uuid, String name) {
        Entry e = byUuid.get(uuid.toString().replace("-", ""));
        return e != null || name == null ? e : byName.get(name.toLowerCase(Locale.ROOT));
    }

    public static Entry findByName(String name) {
        return byName.get(name.toLowerCase(Locale.ROOT));
    }

    private static boolean visible(Entry e, String mode) {
        return e.tiers().containsKey(mode) && (config.showRetired || !e.retired().contains(mode));
    }

    private static String highest(Entry e) {
        return MODES.stream().filter(m -> visible(e, m))
                .max(Comparator.comparingInt((String m) -> ORDER.indexOf(e.tiers().get(m)))).orElse(null);
    }

    public static MutableComponent tierText(Entry e, String mode, boolean icon) {
        MutableComponent out = Component.empty();
        if (icon) {
            char c = (char) (0xE9A1 + MODES.indexOf(mode));
            out.append(Component.literal(String.valueOf(c)).withStyle(s -> s.withColor(0xFFFFFF)));
        }
        boolean retired = e.retired().contains(mode);
        String tier = e.tiers().get(mode);
        int color = config.color(retired ? "Retired" : tier);
        return out.append(Component.literal((retired ? "R" : "") + tier).withStyle(s -> s.withColor(color)));
    }

    /** Puts the tier in front of a name. Returns the name unchanged if there is none. */
    public static Component decorate(UUID uuid, String name, Component original) {
        if (System.currentTimeMillis() - lastFetch > REFRESH_MS) refresh();
        if (!config.enabled) return original;
        Entry e = find(uuid, name);
        if (e == null) return original;

        MutableComponent prefix;
        if (config.gamemode.equals("all")) {
            prefix = Component.empty();
            boolean any = false;
            for (String mode : MODES) {
                if (!visible(e, mode)) continue;
                if (any) prefix.append(" ");
                prefix.append(tierText(e, mode, config.icons));
                any = true;
            }
            if (!any) return original;
        } else {
            String mode = visible(e, config.gamemode) ? config.gamemode : null;
            if (config.highest == Config.Highest.ALWAYS || (mode == null && config.highest == Config.Highest.WHEN_NOT_FOUND)) {
                mode = highest(e);
            }
            if (mode == null) return original;
            prefix = tierText(e, mode, config.icons);
        }
        return prefix.append(Component.literal(" | ").withStyle(ChatFormatting.GRAY)).append(original);
    }
}
