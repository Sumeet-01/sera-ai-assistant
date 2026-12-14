// Convert KHR_materials_pbrSpecularGlossiness → standard PBR metallic-roughness
// This modifies the JSON chunk of the GLB in-place

const fs = require('fs');
const path = require('path');

const inputPath = path.join(__dirname, '../public/models/sera_avatar.glb');
const outputPath = path.join(__dirname, '../public/models/sera_avatar_pbr.glb');

const buffer = fs.readFileSync(inputPath);

// Parse GLB header
const magic = buffer.readUInt32LE(0);
const version = buffer.readUInt32LE(4);
const totalLength = buffer.readUInt32LE(8);

// Chunk 0: JSON
const chunk0Length = buffer.readUInt32LE(12);
const chunk0Type = buffer.readUInt32LE(16);
const jsonStr = buffer.toString('utf8', 20, 20 + chunk0Length);
const gltf = JSON.parse(jsonStr);

// Chunk 1: Binary
const binaryOffset = 20 + chunk0Length;
const chunk1Length = buffer.readUInt32LE(binaryOffset);
const chunk1Type = buffer.readUInt32LE(binaryOffset + 4);
const binaryData = buffer.slice(binaryOffset + 8, binaryOffset + 8 + chunk1Length);

console.log('Converting KHR_materials_pbrSpecularGlossiness → standard PBR...\n');

// Convert each material
(gltf.materials || []).forEach((m, i) => {
  const ext = m.extensions?.KHR_materials_pbrSpecularGlossiness;
  if (!ext) return;
  
  console.log(`  [${i}] "${m.name}":`);
  
  // Initialize PBR metallic-roughness if not present
  if (!m.pbrMetallicRoughness) {
    m.pbrMetallicRoughness = {};
  }
  
  const pbr = m.pbrMetallicRoughness;
  
  // Convert diffuseTexture → baseColorTexture
  if (ext.diffuseTexture) {
    pbr.baseColorTexture = ext.diffuseTexture;
    console.log(`    diffuseTexture[${ext.diffuseTexture.index}] → baseColorTexture`);
  }
  
  // Convert diffuseFactor → baseColorFactor
  if (ext.diffuseFactor) {
    pbr.baseColorFactor = ext.diffuseFactor;
    console.log(`    diffuseFactor: [${ext.diffuseFactor.map(v => v.toFixed(3)).join(', ')}]`);
  }
  
  // Convert glossinessFactor → roughnessFactor
  // roughness = 1 - glossiness
  if (ext.glossinessFactor !== undefined) {
    pbr.roughnessFactor = 1.0 - ext.glossinessFactor;
    console.log(`    glossiness ${ext.glossinessFactor.toFixed(2)} → roughness ${pbr.roughnessFactor.toFixed(2)}`);
  }
  
  // Spec-gloss → metallic: carefully tuned per material type
  const specFactor = ext.specularFactor || [0, 0, 0];
  
  // Skin, cloth, hair, eyes = dielectric (non-metallic)
  // Only ring should be metallic
  const metallicMap = {
    'body': 0.0,        // Skin — never metallic
    'cloth': 0.0,       // Fabric — never metallic
    'eyelash': 0.0,     // Hair
    'eyes_inner': 0.0,  // Eyeball
    'eyes_outer': 0.0,  // Cornea — transparent/refractive
    'material': 0.0,    // Generic material (skin areas)
    'ground': 0.0,      // Ground plane
    'hair_inner': 0.0,  // Hair
    'hair_outer': 0.0,  // Hair
    'light': 0.0,       // Light gizmo
    'ring': 0.9,        // Metallic ring/jewelry
    'tear': 0.0,        // Tear drop — transparent
  };
  pbr.metallicFactor = metallicMap[m.name] ?? 0.0;
  console.log(`    specular [${specFactor.map(v=>v.toFixed(2)).join(', ')}] → metallic ${pbr.metallicFactor.toFixed(2)}`);
  
  // Remove the extension from this material
  delete m.extensions.KHR_materials_pbrSpecularGlossiness;
  if (Object.keys(m.extensions).length === 0) {
    delete m.extensions;
  }
});

// Remove the extension from the global lists
gltf.extensionsUsed = (gltf.extensionsUsed || []).filter(e => e !== 'KHR_materials_pbrSpecularGlossiness');
gltf.extensionsRequired = (gltf.extensionsRequired || []).filter(e => e !== 'KHR_materials_pbrSpecularGlossiness');
if (gltf.extensionsUsed.length === 0) delete gltf.extensionsUsed;
if (gltf.extensionsRequired?.length === 0) delete gltf.extensionsRequired;

// Re-serialize JSON
let newJsonStr = JSON.stringify(gltf);
// Pad to 4-byte alignment with spaces
while (newJsonStr.length % 4 !== 0) newJsonStr += ' ';

const newJsonBuffer = Buffer.from(newJsonStr, 'utf8');
const newJsonLength = newJsonBuffer.length;

// Build new GLB
const newTotalLength = 12 + 8 + newJsonLength + 8 + chunk1Length;
const outputBuffer = Buffer.alloc(newTotalLength);

// Header
outputBuffer.writeUInt32LE(0x46546C67, 0); // magic
outputBuffer.writeUInt32LE(2, 4); // version
outputBuffer.writeUInt32LE(newTotalLength, 8); // total length

// JSON chunk
outputBuffer.writeUInt32LE(newJsonLength, 12); // chunk length
outputBuffer.writeUInt32LE(0x4E4F534A, 16); // chunk type: JSON
newJsonBuffer.copy(outputBuffer, 20);

// Binary chunk
const binOffset = 20 + newJsonLength;
outputBuffer.writeUInt32LE(chunk1Length, binOffset);
outputBuffer.writeUInt32LE(0x004E4942, binOffset + 4); // chunk type: BIN
binaryData.copy(outputBuffer, binOffset + 8);

fs.writeFileSync(outputPath, outputBuffer);
console.log(`\nOutput written to: ${outputPath}`);
console.log(`Original: ${(totalLength / 1024 / 1024).toFixed(2)} MB → New: ${(newTotalLength / 1024 / 1024).toFixed(2)} MB`);
