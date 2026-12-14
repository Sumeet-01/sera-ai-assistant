// Detailed analysis of texture assignments and missing baseColorTextures
const fs = require('fs');
const path = require('path');

const glbPath = path.join(__dirname, '../public/models/sera_avatar.glb');
const buffer = fs.readFileSync(glbPath);
const chunk0Length = buffer.readUInt32LE(12);
const jsonStr = buffer.toString('utf8', 20, 20 + chunk0Length);
const gltf = JSON.parse(jsonStr);

// List ALL used texture indices (normal, emissive, baseColor)
const usedTextures = new Set();
const matToTextures = {};

(gltf.materials || []).forEach((m, i) => {
  const pbr = m.pbrMetallicRoughness || {};
  matToTextures[i] = { name: m.name, textures: [] };
  
  if (pbr.baseColorTexture) { usedTextures.add(pbr.baseColorTexture.index); matToTextures[i].textures.push(`baseColor:${pbr.baseColorTexture.index}`); }
  if (pbr.metallicRoughnessTexture) { usedTextures.add(pbr.metallicRoughnessTexture.index); matToTextures[i].textures.push(`metallicRoughness:${pbr.metallicRoughnessTexture.index}`); }
  if (m.normalTexture) { usedTextures.add(m.normalTexture.index); matToTextures[i].textures.push(`normal:${m.normalTexture.index}`); }
  if (m.emissiveTexture) { usedTextures.add(m.emissiveTexture.index); matToTextures[i].textures.push(`emissive:${m.emissiveTexture.index}`); }
  if (m.occlusionTexture) { usedTextures.add(m.occlusionTexture.index); matToTextures[i].textures.push(`occlusion:${m.occlusionTexture.index}`); }
});

console.log('=== USED TEXTURES (already assigned) ===');
console.log([...usedTextures].sort((a,b) => a-b).join(', '));

console.log('\n=== UNUSED TEXTURES (candidates for baseColor) ===');
for (let i = 0; i < gltf.textures.length; i++) {
  if (!usedTextures.has(i)) {
    const img = gltf.images[gltf.textures[i].source];
    console.log(`  Texture[${i}]: ${img?.mimeType} bufferView=${img?.bufferView}`);
  }
}

console.log('\n=== MATERIAL → TEXTURE MAPPING ===');
for (const [k, v] of Object.entries(matToTextures)) {
  console.log(`  [${k}] ${v.name}: ${v.textures.length > 0 ? v.textures.join(', ') : 'NO TEXTURES'}`);
}

// Look for Sketchfab extensions
console.log('\n=== EXTENSIONS ===');
if (gltf.extensionsUsed) console.log('Used:', gltf.extensionsUsed);
if (gltf.extensionsRequired) console.log('Required:', gltf.extensionsRequired);

(gltf.materials || []).forEach((m, i) => {
  if (m.extensions) {
    console.log(`\n  Material[${i}] "${m.name}" extensions:`, JSON.stringify(m.extensions, null, 2));
  }
});

// Check bufferView sizes to identify large textures (likely diffuse maps)
console.log('\n=== TEXTURE BUFFER SIZES ===');
(gltf.images || []).forEach((img, i) => {
  const bv = gltf.bufferViews[img.bufferView];
  console.log(`  Image[${i}] → bufferView[${img.bufferView}] size=${(bv.byteLength / 1024).toFixed(0)}KB ${img.mimeType}`);
});
