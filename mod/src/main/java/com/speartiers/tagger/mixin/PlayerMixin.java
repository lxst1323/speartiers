package com.speartiers.tagger.mixin;

import com.llamalad7.mixinextras.injector.ModifyReturnValue;
import com.speartiers.tagger.SpearTiers;
import net.minecraft.network.chat.Component;
import net.minecraft.world.entity.player.Player;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;

@Mixin(Player.class)
public class PlayerMixin {
    @ModifyReturnValue(method = "getDisplayName", at = @At("RETURN"))
    private Component speartiers$addTier(Component original) {
        Player self = (Player) (Object) this;
        return SpearTiers.decorate(self.getUUID(), self.getScoreboardName(), original);
    }
}
