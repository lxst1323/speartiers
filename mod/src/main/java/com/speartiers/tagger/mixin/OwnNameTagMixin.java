package com.speartiers.tagger.mixin;

import com.speartiers.tagger.SpearTiers;
import net.minecraft.client.Minecraft;
import net.minecraft.client.renderer.entity.LivingEntityRenderer;
import net.minecraft.world.entity.LivingEntity;
import org.spongepowered.asm.mixin.Mixin;
import org.spongepowered.asm.mixin.injection.At;
import org.spongepowered.asm.mixin.injection.Inject;
import org.spongepowered.asm.mixin.injection.callback.CallbackInfoReturnable;

/** Vanilla never draws your own name tag. This shows it in third person (F5). */
@Mixin(LivingEntityRenderer.class)
public class OwnNameTagMixin {
    @Inject(method = "shouldShowName(Lnet/minecraft/world/entity/LivingEntity;D)Z", at = @At("HEAD"), cancellable = true, require = 0)
    private void speartiers$showOwnName(LivingEntity entity, double distance, CallbackInfoReturnable<Boolean> cir) {
        Minecraft mc = Minecraft.getInstance();
        if (!SpearTiers.config.enabled || entity != mc.player || mc.options.getCameraType().isFirstPerson()) return;
        if (Minecraft.renderNames() && SpearTiers.find(entity.getUUID(), mc.player.getScoreboardName()) != null) {
            cir.setReturnValue(true);
        }
    }
}
