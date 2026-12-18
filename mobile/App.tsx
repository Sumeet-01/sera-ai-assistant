import { StatusBar } from 'expo-status-bar';
import { useState, useRef } from 'react';
import { 
  Text, 
  View, 
  TextInput, 
  TouchableOpacity, 
  ScrollView,
  KeyboardAvoidingView,
  Platform,
  ActivityIndicator
} from 'react-native';
import { useDonnaSocket } from './src/hooks/useDonnaSocket';
import { Audio } from 'expo-av';

// Backend base URL. Default localhost works in a simulator (shares the
// Mac's network). On a physical phone set EXPO_PUBLIC_API_URL in
// mobile/.env to your Mac's LAN address, e.g. http://192.168.1.42:8000
// (see mobile/.env.example). Optional EXPO_PUBLIC_DONNA_API_TOKEN is
// sent when the backend requires DONNA_API_TOKEN auth.
const API_URL = process.env.EXPO_PUBLIC_API_URL || "http://localhost:8000";
const API_TOKEN = process.env.EXPO_PUBLIC_DONNA_API_TOKEN || "";
// Single local user — shares memory/sessions with the web app.
const DEV_USER_ID = "00000000-0000-0000-0000-000000000001";
const WS_URL = API_URL.replace(/^http/, "ws") + `/ws/${DEV_USER_ID}`
  + (API_TOKEN ? `?token=${encodeURIComponent(API_TOKEN)}` : "");

function makeSessionId(): string {
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });
}

export default function App() {
  const [inputText, setInputText] = useState("");
  const [isRecording, setIsRecording] = useState(false);
  const recordingRef = useRef<Audio.Recording | null>(null);
  const sessionIdRef = useRef(makeSessionId());

  const { messages, isConnected, isTyping, sendMessage } = useDonnaSocket(WS_URL, sessionIdRef.current);

  const handleSend = () => {
    if (inputText.trim()) {
      sendMessage(inputText);
      setInputText("");
    }
  };

  const toggleRecording = async () => {
    try {
      if (isRecording) {
        setIsRecording(false);
        const recording = recordingRef.current;
        if (recording) {
          await recording.stopAndUnloadAsync();
          const uri = recording.getURI();
          
          if (uri) {
            // =========================================================================
            // HYBRID MOBILE VOICE ARCHITECTURE
            // Phase 4 Primary: Stream audio payload to backend faster-whisper endpoint.
            // Future Architecture: Automatically detect network conditions. If degraded 
            // or offline, switch to local on-device Expo Speech STT fallback.
            // =========================================================================

            const formData = new FormData();
            formData.append('file', {
              uri: uri,
              name: 'audio.m4a',
              type: 'audio/m4a'
            } as any);

            // Upload to backend STT
            fetch(`${API_URL}/api/v1/perception/stt`, {
              method: 'POST',
              body: formData,
              headers: API_TOKEN ? { Authorization: `Bearer ${API_TOKEN}` } : undefined,
            })
            .then(res => res.json())
            .then(data => {
              if (data.status === 'ok' && data.text) {
                setInputText(prev => prev ? `${prev} ${data.text}` : data.text);
              }
            })
            .catch(err => console.error("STT Error:", err));
          }
        }
      } else {
        await Audio.requestPermissionsAsync();
        await Audio.setAudioModeAsync({
          allowsRecordingIOS: true,
          playsInSilentModeIOS: true,
        });

        const { recording } = await Audio.Recording.createAsync(
          Audio.RecordingOptionsPresets.HIGH_QUALITY
        );
        recordingRef.current = recording;
        setIsRecording(true);
      }
    } catch (err) {
      console.error('Failed to start recording', err);
    }
  };

  return (
    <KeyboardAvoidingView 
      behavior={Platform.OS === 'ios' ? 'padding' : 'height'}
      className="flex-1 bg-black"
    >
      <StatusBar style="light" />
      
      {/* Header */}
      <View className="pt-14 pb-4 px-6 border-b border-white/10 flex-row items-center justify-between">
        <View className="flex-row items-center">
          <View className={`w-2 h-2 rounded-full mr-2 ${isConnected ? 'bg-green-500' : 'bg-red-500'}`} />
          <Text className="text-white text-lg font-semibold tracking-tight">Donna</Text>
        </View>
        <View className="w-8 h-8 rounded-full bg-white/10 items-center justify-center">
          {/* Menu icon placeholder */}
          <Text className="text-white text-xs">≡</Text>
        </View>
      </View>

      {/* Messages */}
      <ScrollView className="flex-1 px-4 py-4">
        {messages.length === 0 && (
          <View className="flex-1 items-center justify-center mt-20">
            <View className="w-16 h-16 rounded-full bg-white mb-6 shadow-[0_0_40px_rgba(255,255,255,0.4)]" />
            <Text className="text-[#888888] text-sm text-center px-10">
              I am connected to your core machine. I can control it remotely or assist you here.
            </Text>
          </View>
        )}

        {messages.map((msg, idx) => (
          <View 
            key={idx} 
            className={`mb-4 max-w-[85%] rounded-2xl px-4 py-3 ${
              msg.role === 'user' 
                ? 'bg-white/10 self-end rounded-br-sm' 
                : 'bg-transparent self-start'
            }`}
          >
            <Text className="text-white text-base leading-relaxed">
              {msg.content}
            </Text>
          </View>
        ))}

        {isTyping && (
          <View className="self-start mb-4">
            <ActivityIndicator color="#888" size="small" />
          </View>
        )}
      </ScrollView>

      {/* Input */}
      <View className="p-4 bg-black/90">
        <View className="flex-row items-end bg-white/5 rounded-3xl p-1 pr-2">
          <TouchableOpacity 
            onPress={toggleRecording}
            className={`p-3 rounded-full ${isRecording ? 'bg-red-500/20' : ''}`}
          >
            {/* Mic icon placeholder */}
            <Text className={`text-xl ${isRecording ? 'text-red-500' : 'text-gray-400'}`}>
              🎤
            </Text>
          </TouchableOpacity>
          
          <TextInput
            className="flex-1 text-white text-base max-h-32 min-h-[44px] px-2 py-3"
            placeholder="Message Donna.."
            placeholderTextColor="#555"
            multiline
            value={inputText}
            onChangeText={setInputText}
          />
          
          <TouchableOpacity 
            onPress={handleSend}
            disabled={!inputText.trim()}
            className={`p-3 rounded-full ml-1 mb-1 ${inputText.trim() ? 'bg-white' : 'bg-white/20'}`}
          >
            <Text className={inputText.trim() ? 'text-black font-bold' : 'text-black/50 font-bold'}>
              ↑
            </Text>
          </TouchableOpacity>
        </View>
      </View>
    </KeyboardAvoidingView>
  );
}
