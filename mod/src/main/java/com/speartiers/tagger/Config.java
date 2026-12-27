package com.speartiers.tagger;

import com.google.gson.Gson;
import com.google.gson.GsonBuilder;
import net.fabricmc.loader.api.FabricLoader;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.LinkedHashMap;
import java.util.Map;

public class Config {
    public enum Highest { NEVER, WHEN_NOT_FOUND, ALWAYS }

    private static final Gson GSON = new GsonBuilder().setPrettyPrinting().create();
    private static final Path FILE = FabricLoader.getInstance().getConfigDir().resolve("speartiers.json");

    public boolean enabled = true;
    public String gamemode = "all";
    public boolean showRetired = true;
    public Highest highest = Highest.WHEN_NOT_FOUND;
    public boolean icons = true;
    public boolean playerList = true;
    public Map<String, String> colors = defaultColors();

    public static Map<String, String> defaultColors() {
        Map<String, String> c = new LinkedHashMap<>();
        String[][] values = {{"HT1", "#E8BA3A"}, {"LT1", "#D5B355"}, {"HT2", "#C4D3E7"}, {"LT2", "#A0A7B2"},
                {"HT3", "#F89F5A"}, {"LT3", "#C67B42"}, {"HT4", "#81749A"}, {"LT4", "#655B79"},
                {"HT5", "#8F82A8"}, {"LT5", "#655B79"}, {"Retired", "#A2D6FF"}};
        for (String[] v : values) c.put(v[0], v[1]);
        return c;
    }

    public int color(String key) {
        try {
            return Integer.parseInt(colors.getOrDefault(key, "#D3D3D3").replace("#", ""), 16) & 0xFFFFFF;
        } catch (NumberFormatException e) {
            return 0xD3D3D3;
        }
    }

    public static Config load() {
        try {
            if (Files.exists(FILE)) {
                Config c = GSON.fromJson(Files.readString(FILE), Config.class);
                if (c != null) {
                    Map<String, String> merged = defaultColors();
                    if (c.colors != null) merged.putAll(c.colors);
                    c.colors = merged;
                    if (c.highest == null) c.highest = Highest.WHEN_NOT_FOUND;
                    if (c.gamemode == null) c.gamemode = "all";
                    return c;
                }
            }
        } catch (Exception e) {
            SpearTiers.LOGGER.warn("Could not read config", e);
        }
        return new Config();
    }

    public void save() {
        try {
            Files.writeString(FILE, GSON.toJson(this));
        } catch (Exception e) {
            SpearTiers.LOGGER.warn("Could not save config", e);
        }
    }
}
