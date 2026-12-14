# v0.9.1 Early Release — patch 0294

- Nuove modalità Auto, CPU/RAM e GPU NVIDIA, con fallback CPU nei casi hardware previsti.
- Runtime CPU separato, destinato anche a PC con 32 GB RAM e GPU di fascia bassa (ad esempio GTX 1050 2–3 GB).
- Controlli di ownership del runtime via API Windows nativa, senza rimuovere i controlli di sicurezza.
- Sul PC RTX 3060, tre confronti paired dell'EXE: mediana delle variazioni −31,46% prima risposta e −39,64% latenza mediana a caldo; 24/24 risposte e citazioni comuni identiche. Il confronto non qualifica l'accuratezza generale né la RAM a identico carico per gli EXE.
- Setup automatico Windows x64 e ZIP portabili con SHA-256. Il Setup completa entrambe le modalità con 35 DLL del wheel ufficiale PyTorch, senza redistribuire direttamente tali DLL. Il GGUF Bonsai 2.5 (6,23 GB) viene scaricato al primo avvio se mancante.

**Limitazione della Early Release:** inferenza CPU reale verificata su Windows in modalità CPU forzata nella 0293, con NVIDIA presente. La 0294 conserva il percorso CPU, ma non è ancora stata collaudata su un PC Windows fisicamente privo di NVIDIA o sulla GTX 1050 reale. La pubblicazione anticipata non equivale a tale qualificazione. La velocità CPU dipende dall'hardware e può richiedere diversi minuti per risposta.

Il motore RAG resta quello congelato del ramo hardware. Per installazione, requisiti, note di licenza e limiti consultare il README della release. La v0.9.0 non viene sostituita o modificata.
