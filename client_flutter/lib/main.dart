import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:file_picker/file_picker.dart';

import 'package:flutter/material.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';

const _tokenStorage = FlutterSecureStorage();
const _green = Color(0xFFC9F36A);
const _page = Color(0xFF08120E);
const _panel = Color(0xFF0D1A14);
const _termsVersion = '2026-12-05';

String _teamAgeLabel(dynamic rawDays) {
  final days = (rawDays as num?)?.toInt() ?? 0;
  final years = days ~/ 365;
  final months = (days % 365) ~/ 30;
  if (years > 0) return '$years ${years == 1 ? 'ano' : 'anos'}${months > 0 ? ' e $months ${months == 1 ? 'mês' : 'meses'}' : ''}';
  if (months > 0) return '$months ${months == 1 ? 'mês' : 'meses'}';
  return '$days ${days == 1 ? 'dia' : 'dias'}';
}

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final prefs = await SharedPreferences.getInstance();
  final token = await _tokenStorage.read(key: 'access_token');
  runApp(RssCompanionApp(
    initialToken: token,
    initialUsername: prefs.getString('username') ?? '',
    initialBaseUrl: prefs.getString('api_base_url') ?? '',
    initialRole: prefs.getString('account_role') ?? 'player',
  ));
}

class RssCompanionApp extends StatefulWidget {
  const RssCompanionApp({super.key, this.initialToken, required this.initialUsername, required this.initialBaseUrl, required this.initialRole});
  final String? initialToken;
  final String initialUsername;
  final String initialBaseUrl;
  final String initialRole;

  @override
  State<RssCompanionApp> createState() => _RssCompanionAppState();
}

class _RssCompanionAppState extends State<RssCompanionApp> {
  late String? _token = widget.initialToken;
  late String _username = widget.initialUsername;
  late String _baseUrl = widget.initialBaseUrl;
  late String _role = widget.initialRole;

  Future<void> _signedIn(String token, String username, String baseUrl, String role) async {
    final prefs = await SharedPreferences.getInstance();
    await _tokenStorage.write(key: 'access_token', value: token);
    await prefs.setString('username', username);
    await prefs.setString('api_base_url', baseUrl);
    await prefs.setString('account_role', role);
    setState(() { _token = token; _username = username; _baseUrl = baseUrl; _role = role; });
  }

  Future<void> _signedOut() async {
    if (_token != null && _baseUrl.isNotEmpty) {
      try { await ApiClient(_baseUrl, _token).send('POST', '/auth/logout'); } catch (_) {}
    }
    await _tokenStorage.delete(key: 'access_token');
    if (!mounted) return;
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove('account_role');
    setState(() { _token = null; _username = ''; _role = 'player'; });
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'RSS Companion',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        brightness: Brightness.dark,
        scaffoldBackgroundColor: _page,
        colorScheme: ColorScheme.fromSeed(seedColor: _green, brightness: Brightness.dark, surface: _panel),
        useMaterial3: true,
        inputDecorationTheme: InputDecorationTheme(
          filled: true,
          fillColor: const Color(0xFF111611),
          border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: Color(0xFF374136))),
          enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: const BorderSide(color: Color(0xFF374136))),
        ),
      ),
      home: _token == null
          ? LoginPage(initialBaseUrl: _baseUrl, onSignedIn: _signedIn)
          : MainShell(token: _token!, username: _username, role: _role, baseUrl: _baseUrl, onLogout: _signedOut),
    );
  }
}

class ApiClient {
  ApiClient(String baseUrl, this.token) : baseUrl = baseUrl.trim().replaceFirst(RegExp(r'/+$'), '');
  final String baseUrl;
  final String? token;

  Future<Uint8List> getBytes(String path) async {
    final headers = <String, String>{};
    if (token != null && token!.isNotEmpty) headers['Authorization'] = 'Bearer $token';
    final response = await http.get(Uri.parse('$baseUrl$path'), headers: headers).timeout(const Duration(seconds: 30));
    if (response.statusCode < 200 || response.statusCode >= 300) throw ApiException('Não foi possível carregar a imagem (HTTP ${response.statusCode}).');
    return response.bodyBytes;
  }

  Future<Map<String, dynamic>> sendMultipart(String path, {required Map<String, String> fields, required Map<String, PlatformFile> files}) async {
    final request = http.MultipartRequest('PUT', Uri.parse('$baseUrl$path'));
    if (token != null && token!.isNotEmpty) request.headers['Authorization'] = 'Bearer $token';
    request.fields.addAll(fields);
    for (final entry in files.entries) {
      final bytes = entry.value.bytes;
      if (bytes == null) throw const ApiException('Não foi possível ler o arquivo escolhido.');
      request.files.add(http.MultipartFile.fromBytes(entry.key, bytes, filename: entry.value.name));
    }
    final streamed = await request.send().timeout(const Duration(seconds: 60));
    final response = await http.Response.fromStream(streamed);
    Map<String, dynamic> data;
    try { final decoded = jsonDecode(utf8.decode(response.bodyBytes)); data = decoded is Map<String, dynamic> ? decoded : <String, dynamic>{}; }
    catch (_) { data = <String, dynamic>{}; }
    if (response.statusCode < 200 || response.statusCode >= 300) throw ApiException(data['error']?.toString() ?? 'Falha ao enviar perfil (HTTP ${response.statusCode}).');
    return data;
  }

  Future<Map<String, dynamic>> send(String method, String path, {Map<String, dynamic>? body}) async {
    final uri = Uri.parse('$baseUrl$path');
    final headers = <String, String>{'Accept': 'application/json'};
    if (body != null) headers['Content-Type'] = 'application/json';
    if (token != null && token!.isNotEmpty) headers['Authorization'] = 'Bearer $token';
    late http.Response response;
    switch (method) {
      case 'GET': response = await http.get(uri, headers: headers).timeout(const Duration(seconds: 20)); break;
      case 'POST': response = await http.post(uri, headers: headers, body: body == null ? null : jsonEncode(body)).timeout(const Duration(seconds: 20)); break;
      case 'PUT': response = await http.put(uri, headers: headers, body: body == null ? null : jsonEncode(body)).timeout(const Duration(seconds: 20)); break;
      case 'DELETE': response = await http.delete(uri, headers: headers, body: body == null ? null : jsonEncode(body)).timeout(const Duration(seconds: 20)); break;
      default: throw const ApiException('Operação não suportada.');
    }
    Map<String, dynamic> data;
    try {
      final decoded = jsonDecode(utf8.decode(response.bodyBytes));
      data = decoded is Map<String, dynamic> ? decoded : <String, dynamic>{};
    } catch (_) { data = <String, dynamic>{}; }
    if (response.statusCode < 200 || response.statusCode >= 300) {
      throw ApiException(data['error']?.toString() ?? 'Falha ao conectar (HTTP ${response.statusCode}).');
    }
    return data;
  }
}

class ApiException implements Exception {
  const ApiException(this.message);
  final String message;
  @override
  String toString() => message;
}

const String _termsText = r'''1. SOBRE A COMUNIDADE
A RSS Comunidade é um projeto independente feito por fãs de Realistic Street Soccer. Não é oficial e não representa, não é afiliado nem é administrado pela Roblox ou pelos criadores do jogo.
Ao criar uma conta, você concorda em usar o site de forma respeitosa e conforme estes termos e os regulamentos específicos de cada campeonato.

2. CADASTRO E SEGURANÇA
• Informe dados corretos e mantenha sua senha do site protegida.
• Nunca informe a senha da sua conta Roblox. O site não solicita nem precisa dela.
• Seu nick Roblox serve para localizar sua conta na comunidade; seu nick do site é a identidade usada para entrar e aparecer no site.
• Você é responsável pelo uso da sua conta. Avise a equipe se suspeitar de acesso indevido.

3. PERFIS, ESTATÍSTICAS E RELATÓRIOS
• As informações de perfil, gols, assistências, saves, posição e plataforma devem ser verdadeiras e atualizadas.
• Os números de gols e assistências enviados por times só entram nos rankings depois de revisão e confirmação da equipe autorizada.
• O site pode corrigir ou recusar relatórios inconsistentes, duplicados ou sem comprovação suficiente. A imagem da cartinha é referência visual; o site não confirma automaticamente sua autenticidade.
• Não use contas falsas, relatórios combinados ou outros meios para manipular rankings, votos, inscrições ou resultados.

4. CONDUTA E COMUNICAÇÃO
• Não assedie, ameace, discrimine, faça spam, se passe por outra pessoa nem publique conteúdo ilegal ou que exponha dados privados de terceiros.
• Conversas privadas do site ficam disponíveis apenas entre amigos aceitos. Avisos automáticos da comunidade são entregues na caixa de avisos do site e não são conversas privadas.
• Não compartilhe senhas, códigos de acesso, dados financeiros ou outras informações sensíveis em perfis ou conversas.

5. TIMES, VOTOS E CAMPEONATOS
• Pedidos de filiação, relatórios de partidas, votos e títulos podem ser analisados pela equipe. A equipe pode pedir correções ou recusar registros.
• Rankings do site são classificações comunitárias, não rankings oficiais do Roblox ou do jogo.
• Cada campeonato pode ter regulamento, formato, vagas, regras de inscrição e conduta próprios. Leia e siga o regulamento daquela edição.
• O criador/equipe pode ajustar calendário, chaveamento ou inscrições por motivos de organização, comunicando as mudanças na comunidade.

6. DENÚNCIAS E MODERAÇÃO
Denúncias são revisadas por moderadores autorizados. O volume de denúncias, sozinho, não aplica punição: a equipe precisa confirmar os registros conforme as regras da comunidade. Medidas podem incluir restrição de chat, bloqueio temporário ou encerramento de acesso em casos graves ou repetidos.

7. DADOS E DISPONIBILIDADE
O site armazena os dados necessários para oferecer contas, perfis, mensagens, estatísticas, rankings, relatórios e campeonatos. Algumas informações do perfil e dos rankings ficam visíveis a outros membros conectados. A equipe pode acessar dados necessários para suporte, segurança e moderação.
Este projeto comunitário pode passar por manutenção, mudanças ou interrupções. Faça sua própria cópia das imagens e informações importantes que enviar.

8. ATUALIZAÇÕES DOS TERMOS
Estes termos podem ser atualizados para refletir mudanças no funcionamento da comunidade. A versão vigente e a data aparecem no topo. Quando necessário, o site poderá pedir uma nova confirmação para continuar usando ou criar uma conta.''';

class LoginPage extends StatefulWidget {
  const LoginPage({super.key, required this.initialBaseUrl, required this.onSignedIn});
  final String initialBaseUrl;
  final Future<void> Function(String token, String username, String baseUrl, String role) onSignedIn;
  @override
  State<LoginPage> createState() => _LoginPageState();
}

class _LoginPageState extends State<LoginPage> {
  late final _server = TextEditingController(text: widget.initialBaseUrl);
  final _username = TextEditingController();
  final _password = TextEditingController();
  final _teamName = TextEditingController();
  final _email = TextEditingController();
  final _robloxNick = TextEditingController();
  bool _acceptedTerms = false;
  bool _register = false;
  bool _busy = false;
  String _role = 'player';
  String? _error;

  @override
  void dispose() { _server.dispose(); _username.dispose(); _password.dispose(); _teamName.dispose(); _email.dispose(); _robloxNick.dispose(); super.dispose(); }

  Future<void> _showTerms() async {
    final accepted = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        backgroundColor: _panel,
        title: const Text('Termos de Uso · RSS Comunidade'),
        content: SizedBox(width: 640, height: 470, child: SingleChildScrollView(child: Text(_termsText, style: TextStyle(color: Colors.grey.shade300, height: 1.55, fontSize: 12)))),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Voltar')),
          FilledButton(onPressed: () => Navigator.pop(context, true), child: const Text('Li e aceito os termos')),
        ],
      ),
    );
    if (accepted == true && mounted) setState(() => _acceptedTerms = true);
  }

  Future<void> _submit() async {
    final base = _server.text.trim().replaceFirst(RegExp(r'/+$'), '');
    if (!(base.startsWith('https://') || base.startsWith('http://localhost') || base.startsWith('http://127.0.0.1'))) {
      setState(() => _error = 'Informe um endereço HTTPS. Para teste local, use http://127.0.0.1:8001/api/v1.');
      return;
    }
    if (_username.text.trim().isEmpty || _password.text.isEmpty) {
      setState(() => _error = 'Preencha usuário e senha.');
      return;
    }
    if (_register && !RegExp(r'^[^\s@]+@[^\s@]+\.[^\s@]+$').hasMatch(_email.text.trim())) {
      setState(() => _error = 'Digite um e-mail válido.');
      return;
    }
    if (_register && !RegExp(r'^[A-Za-z0-9_]{3,20}$').hasMatch(_robloxNick.text.trim())) {
      setState(() => _error = 'O nick do Roblox precisa ter 3–20 letras, números ou _.');
      return;
    }
    if (_register && _password.text.length < 8) {
      setState(() => _error = 'A senha precisa ter pelo menos 8 caracteres.');
      return;
    }
    if (_register && !_acceptedTerms) {
      setState(() => _error = 'Leia e aceite os Termos de Uso para criar a conta.');
      return;
    }
    if (_register && _role == 'team' && _teamName.text.trim().length < 3) {
      setState(() => _error = 'Informe o nome do time (mínimo 3 caracteres).');
      return;
    }
    setState(() { _busy = true; _error = null; });
    try {
      final client = ApiClient(base, null);
      final body = <String, dynamic>{
        'username': _username.text.trim(),
        'password': _password.text,
        'role': _role,
      };
      if (_register) {
        body['email'] = _email.text.trim();
        body['game_username'] = _robloxNick.text.trim();
        body['accepted_terms'] = _acceptedTerms;
        body['terms_version'] = _termsVersion;
      }
      if (_register && _role == 'team') body['team_name'] = _teamName.text.trim();
      final data = await client.send('POST', _register ? '/auth/register' : '/auth/login', body: body);
      final user = data['user'] as Map<String, dynamic>? ?? {};
      await widget.onSignedIn(data['token'] as String, user['username']?.toString() ?? _username.text.trim(), base, user['role']?.toString() ?? _role);
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    } finally { if (mounted) setState(() => _busy = false); }
  }

  Widget _roleCard(String value, IconData icon, String title, String subtitle) {
    final selected = _role == value;
    return Expanded(child: InkWell(
      borderRadius: BorderRadius.circular(14),
      onTap: () => setState(() { _role = value; _error = null; }),
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 180),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: selected ? const Color(0xFF1C2B1D) : const Color(0xFF101812),
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: selected ? _green : const Color(0xFF2B382D), width: selected ? 1.4 : 1),
        ),
        child: Row(children: [
          Icon(icon, color: selected ? _green : Colors.grey.shade500, size: 22),
          const SizedBox(width: 10),
          Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(title, style: TextStyle(fontWeight: FontWeight.w800, color: selected ? Colors.white : Colors.grey.shade300)),
            const SizedBox(height: 3),
            Text(subtitle, style: TextStyle(fontSize: 10, color: Colors.grey.shade500)),
          ])),
          if (selected) const Icon(Icons.check_circle, color: _green, size: 17),
        ]),
      ),
    ));
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Container(
        decoration: const BoxDecoration(gradient: RadialGradient(center: Alignment(-.85, -.9), radius: 1.2, colors: [Color(0xFF1B2B1D), _page])),
        child: Center(child: SingleChildScrollView(padding: const EdgeInsets.all(24), child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 540),
          child: Card(
            color: _panel,
            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(24), side: const BorderSide(color: Color(0xFF2D3C2F))),
            child: Padding(padding: const EdgeInsets.all(30), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
              Row(mainAxisAlignment: MainAxisAlignment.center, children: [
                Container(width: 46, height: 46, decoration: BoxDecoration(color: const Color(0xFF1B291B), borderRadius: BorderRadius.circular(15), border: Border.all(color: _green.withOpacity(.45))), child: const Icon(Icons.sports_soccer, color: _green)),
                const SizedBox(width: 12),
                const Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text('RSS', style: TextStyle(fontWeight: FontWeight.w900, letterSpacing: 2, fontSize: 19)), Text('COMUNIDADE', style: TextStyle(color: _green, fontSize: 9, letterSpacing: 2))]),
              ]),
              const SizedBox(height: 22),
              Text(_register ? 'Monte seu perfil RSS' : 'Que bom ter você de volta.', textAlign: TextAlign.center, style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w900)),
              const SizedBox(height: 6),
              Text(_register ? 'Escolha como você participa da comunidade.' : 'Entre com seu perfil de jogador ou de time.', textAlign: TextAlign.center, style: TextStyle(color: Colors.grey.shade400)),
              const SizedBox(height: 22),
              Text(_register ? 'QUERO CRIAR PERFIL DE' : 'ENTRAR COMO', style: const TextStyle(color: _green, fontSize: 10, fontWeight: FontWeight.bold, letterSpacing: 1.5)),
              const SizedBox(height: 9),
              Row(children: [
                _roleCard('player', Icons.person_outline, 'Jogador', 'Perfil individual'),
                const SizedBox(width: 10),
                _roleCard('team', Icons.shield_outlined, 'Time', 'Perfil da equipe'),
              ]),
              const SizedBox(height: 14),
              if (_register && _role == 'team') ...[
                TextField(controller: _teamName, maxLength: 32, decoration: const InputDecoration(labelText: 'Nome do time', hintText: 'Ex.: Resenha FC', prefixIcon: Icon(Icons.shield_outlined))),
                const SizedBox(height: 12),
              ],
              TextField(controller: _server, keyboardType: TextInputType.url, decoration: const InputDecoration(labelText: 'Endereço do servidor', hintText: 'http://127.0.0.1:8001/api/v1', prefixIcon: Icon(Icons.dns_outlined))),
              const SizedBox(height: 12),
              TextField(controller: _username, autocorrect: false, decoration: const InputDecoration(labelText: 'Nick no site / usuário', prefixIcon: Icon(Icons.alternate_email))),
              if (_register) ...[
                const SizedBox(height: 12),
                TextField(controller: _email, keyboardType: TextInputType.emailAddress, decoration: const InputDecoration(labelText: 'E-mail (obrigatório)', hintText: 'voce@email.com', prefixIcon: Icon(Icons.mail_outline))),
                const SizedBox(height: 12),
                TextField(controller: _robloxNick, autocorrect: false, maxLength: 20, decoration: const InputDecoration(labelText: 'Nick do Roblox (obrigatório)', hintText: 'Seu usuário público no Roblox', prefixIcon: Icon(Icons.sports_soccer))),
              ],
              const SizedBox(height: 12),
              TextField(controller: _password, obscureText: true, decoration: InputDecoration(labelText: _register ? 'Crie uma senha (mínimo 8 caracteres)' : 'Senha', prefixIcon: const Icon(Icons.lock_outline))),
              if (_register) ...[
                const SizedBox(height: 8),
                Row(children: [
                  Checkbox(value: _acceptedTerms, onChanged: (value) => setState(() => _acceptedTerms = value ?? false), activeColor: _green),
                  const Expanded(child: Text('Li e aceito os Termos de Uso do site RSS.', style: TextStyle(fontSize: 12))),
                  TextButton(onPressed: _showTerms, child: const Text('Ler termos')),
                ]),
                Text('Versão $_termsVersion · Seu e-mail não será exibido no perfil público.', style: TextStyle(color: Colors.grey.shade500, fontSize: 10)),
              ],
              if (_error != null) ...[const SizedBox(height: 12), Text(_error!, style: const TextStyle(color: Colors.orangeAccent))],
              const SizedBox(height: 18),
              FilledButton(onPressed: _busy ? null : _submit, child: _busy ? const SizedBox(height: 18, width: 18, child: CircularProgressIndicator(strokeWidth: 2)) : Text(_register ? 'Criar perfil de ${_role == 'team' ? 'time' : 'jogador'}' : 'Entrar na comunidade')),
              TextButton(onPressed: _busy ? null : () => setState(() { _register = !_register; _error = null; }), child: Text(_register ? 'Já tenho uma conta — entrar' : 'Ainda não tenho conta — criar perfil')),
              const SizedBox(height: 2),
              Text('Jogador: nick, posição e plataforma. Time: nome, região e vagas do elenco.', textAlign: TextAlign.center, style: TextStyle(color: Colors.grey.shade500, fontSize: 11, height: 1.5)),
            ])),
          ),
        ))),
      ),
    );
  }
}

class MainShell extends StatefulWidget {
  const MainShell({super.key, required this.token, required this.username, required this.role, required this.baseUrl, required this.onLogout});
  final String token;
  final String username;
  final String role;
  final String baseUrl;
  final Future<void> Function() onLogout;
  @override
  State<MainShell> createState() => _MainShellState();
}

class _AppModule {
  const _AppModule(this.title, this.icon, this.description, this.details);
  final String title;
  final IconData icon;
  final String description;
  final String details;
}

const _appModules = <_AppModule>[
  _AppModule('Início', Icons.home_outlined, 'Painel da comunidade', 'Atalhos para as áreas principais do RSS.'),
  _AppModule('Meu perfil', Icons.person_outline, 'Edite seu perfil de jogador', 'Nome de exibição, nick do jogo, posição, plataforma e bio.'),
  _AppModule('Pesquisa por', Icons.search, 'Busque jogadores e times', 'Pesquise perfis, equipes, posições e vagas abertas.'),
  _AppModule('Amigos', Icons.people_outline, 'Amigos e pedidos', 'Encontre pessoas e gerencie sua lista de amigos.'),
  _AppModule('Times', Icons.shield_outlined, 'Times da comunidade', 'Veja equipes sugeridas, pesquise clubes e peça para entrar.'),
  _AppModule('Elenco', Icons.groups_outlined, 'Elenco do time', 'Gerencie os jogadores e pedidos para entrar.'),
  _AppModule('Transferências', Icons.swap_horiz, 'Mercado de jogadores', 'Convites, pedidos e movimentações entre equipes.'),
  _AppModule('Amistosos', Icons.sports, 'Serviço de amistosos', 'Encontre partidas, converse e registre resultados.'),
  _AppModule('Campeonatos Oficiais', Icons.emoji_events_outlined, 'Campeonatos oficiais', 'Inscrições, fases de grupos e regulamentos.'),
  _AppModule('Top BR', Icons.leaderboard_outlined, 'Ranking brasileiro', 'Classificações, votos e títulos da comunidade.'),
  _AppModule('Estatísticas', Icons.query_stats, 'Cartinhas e estatísticas', 'Envie a comprovação junto do perfil.'),
  _AppModule('Avisos', Icons.notifications_outlined, 'Notificações', 'Acompanhe pedidos, partidas e comunicados.'),
  _AppModule('Chat', Icons.chat_bubble_outline, 'Conversa entre jogadores', 'Chat direto P2P com entrega temporária pelo servidor quando necessário.'),
  _AppModule('Administração', Icons.admin_panel_settings_outlined, 'Ferramentas administrativas', 'Recursos disponíveis apenas para administradores.'),
  _AppModule('Moderação', Icons.gavel_outlined, 'Moderação', 'Denúncias e revisão das atividades da comunidade.'),
  _AppModule('Sobre o RSS', Icons.info_outline, 'Conheça a comunidade', 'Guia sobre amis, campeonatos, Top BR e equipes.'),
];

class _MainShellState extends State<MainShell> {
  int _index = 0;
  bool _menuExpanded = false;
  int _unreadCount = 0;
  String _accountRole = '';
  bool _isAdmin = false;
  bool _isOwner = false;
  final Set<String> _seenNotificationIds = {};
  Timer? _presenceTimer;
  late final ApiClient _api = ApiClient(widget.baseUrl, widget.token);

  @override
  void initState() {
    super.initState();
    _accountRole = widget.role;
    _loadAccountRole();
    _refreshNotifications(initial: true);
    _presenceTimer = Timer.periodic(const Duration(seconds: 15), (_) => _refreshNotifications());
  }

  @override
  void dispose() {
    _presenceTimer?.cancel();
    super.dispose();
  }

  Future<void> _loadAccountRole() async {
    try {
      final responses = await Future.wait([_api.send('GET', '/me/profile'), _api.send('GET', '/admin/status')]);
      final profile = responses[0]['profile'] as Map<String, dynamic>? ?? {};
      final admin = responses[1];
      final role = profile['role']?.toString() ?? 'player';
      if (mounted) setState(() { _accountRole = role; _isAdmin = admin['is_admin'] == true; _isOwner = admin['is_owner'] == true; });
    } catch (_) {}
  }

  Future<void> _refreshNotifications({bool initial = false}) async {
    try {
      final data = await _api.send('GET', '/notifications');
      final rows = (data['notifications'] as List<dynamic>? ?? []).whereType<Map<String, dynamic>>().toList();
      const alertKinds = {'transfer_invite', 'transfer_response', 'friend_request', 'friend_request_accepted', 'friend_request_declined', 'game_invite', 'game_invite_response', 'team_join_request', 'team_trial', 'team_join_accepted', 'team_join_declined', 'tournament_created', 'new_report', 'temporary_ban', 'admin_granted', 'admin_revoked', 'report_reviewed'};
      final fresh = rows.where((row) => !_seenNotificationIds.contains(row['id']?.toString()) && alertKinds.contains(row['kind'])).toList();
      _seenNotificationIds.addAll(rows.map((row) => row['id']?.toString() ?? '').where((id) => id.isNotEmpty));
      if (!mounted) return;
      setState(() => _unreadCount = (data['unread_count'] as num?)?.toInt() ?? 0);
      if (!initial && fresh.isNotEmpty && _index != 11) {
        final first = fresh.first;
        ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(first['title']?.toString() ?? 'Novo aviso do RSS'), duration: const Duration(seconds: 4)));
      }
    } catch (_) {
      // A falha temporária de rede não encerra a sessão; a próxima consulta tenta entregar a fila.
    }
  }

  List<int> get _visibleModuleIndexes => List<int>.generate(_appModules.length, (index) => index)
      .where((index) => index != 10 && index != 12 && index != 14 && (_isAdmin || index != 13) && (_accountRole == 'team' || (index != 5 && index != 6 && index != 7))).toList();

  Widget _currentPage() {
    if (_index == 0) return DashboardPage(username: widget.username, role: _accountRole, onSelect: (i) => setState(() => _index = i));
    if (_index == 1) return ProfilePage(api: _api);
    if (_index == 2) return CommunitySearchPage(api: _api, initialType: 'all', accountRole: _accountRole);
    if (_index == 4) return CommunitySearchPage(api: _api, initialType: 'team', accountRole: _accountRole);
    if (_index == 3) return FriendsPage(api: _api);
    if (_index == 5 && _accountRole == 'team') return TeamRosterPage(api: _api);
    if (_index == 8) return TournamentsPage(api: _api, role: _accountRole);
    if (_index == 13 && _isAdmin) return AdminPage(api: _api, owner: _isOwner);
    if (_index == 6 && _accountRole == 'team') return TransferPage(api: _api);
    if (_index == 11) return NotificationsPage(api: _api, role: _accountRole, onChanged: () { _refreshNotifications(); });
    if (_index == 15) return const AboutPage();
    return ModulePreviewPage(module: _appModules[_index]);
  }

  @override
  Widget build(BuildContext context) {
    final module = _appModules[_index];
    final sidebarWidth = _menuExpanded ? 248.0 : 78.0;
    final visibleIndexes = _visibleModuleIndexes;
    return Scaffold(
      body: Row(children: [
        AnimatedContainer(
          duration: const Duration(milliseconds: 220),
          curve: Curves.easeOutCubic,
          width: sidebarWidth,
          decoration: const BoxDecoration(color: _panel, border: Border(right: BorderSide(color: Color(0xFF293329)))),
          child: Column(children: [
            SizedBox(height: 62, child: Padding(padding: EdgeInsets.symmetric(horizontal: _menuExpanded ? 14 : 8), child: Row(children: [
              const Icon(Icons.sports_soccer, color: _green, size: 27),
              if (_menuExpanded) ...[
                const SizedBox(width: 10),
                const Expanded(child: Column(mainAxisAlignment: MainAxisAlignment.center, crossAxisAlignment: CrossAxisAlignment.start, children: [Text('RSS', style: TextStyle(fontWeight: FontWeight.w900, letterSpacing: 2)), Text('COMUNIDADE', style: TextStyle(fontSize: 8, color: _green, letterSpacing: 1.4))])),
              ] else const Spacer(),
              IconButton(constraints: const BoxConstraints.tightFor(width: 30, height: 30), padding: EdgeInsets.zero, visualDensity: VisualDensity.compact, tooltip: _menuExpanded ? 'Recolher menu' : 'Abrir menu', onPressed: () => setState(() => _menuExpanded = !_menuExpanded), icon: Icon(_menuExpanded ? Icons.chevron_left : Icons.chevron_right, color: Colors.grey.shade300)),
            ]))),
            const Divider(height: 1, color: Color(0xFF293329)),
            Expanded(child: ListView.builder(
              padding: const EdgeInsets.symmetric(vertical: 8, horizontal: 6),
              itemCount: visibleIndexes.length,
              itemBuilder: (context, index) {
                final moduleIndex = visibleIndexes[index];
                final item = _appModules[moduleIndex];
                final selected = moduleIndex == _index;
                return Padding(padding: const EdgeInsets.symmetric(vertical: 2), child: Tooltip(
                  message: _menuExpanded ? '' : item.title,
                  child: Material(color: selected ? const Color(0xFF273426) : Colors.transparent, borderRadius: BorderRadius.circular(10), child: InkWell(
                    borderRadius: BorderRadius.circular(10),
                    onTap: () => setState(() => _index = moduleIndex),
                    child: SizedBox(height: 42, child: Row(children: [
                      SizedBox(width: _menuExpanded ? 46 : 58, child: Stack(clipBehavior: Clip.none, children: [
                        Center(child: Icon(item.icon, size: 19, color: selected ? _green : Colors.grey.shade400)),
                        if (moduleIndex == 11 && _unreadCount > 0 && !_menuExpanded) Positioned(right: 1, top: 0, child: Container(constraints: const BoxConstraints(minWidth: 18, minHeight: 18), padding: const EdgeInsets.symmetric(horizontal: 4), alignment: Alignment.center, decoration: const BoxDecoration(color: Colors.redAccent, shape: BoxShape.circle), child: Text(_unreadCount > 99 ? '99+' : '$_unreadCount', style: const TextStyle(color: Colors.white, fontSize: 8, fontWeight: FontWeight.w900)))), 
                      ])),
                      if (_menuExpanded) Expanded(child: Text(item.title, overflow: TextOverflow.ellipsis, style: TextStyle(fontSize: 12, fontWeight: selected ? FontWeight.w700 : FontWeight.w500, color: selected ? Colors.white : Colors.grey.shade300))),
                      if (_menuExpanded && moduleIndex == 11 && _unreadCount > 0) Padding(padding: const EdgeInsets.only(right: 10), child: Container(padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2), decoration: BoxDecoration(color: Colors.redAccent, borderRadius: BorderRadius.circular(20)), child: Text(_unreadCount > 99 ? '99+' : '$_unreadCount', style: const TextStyle(color: Colors.white, fontSize: 9, fontWeight: FontWeight.bold)))),
                    ])),
                  )),
                ));
              },
            )),
            const Divider(height: 1, color: Color(0xFF293329)),
            SizedBox(height: 54, child: Row(mainAxisAlignment: _menuExpanded ? MainAxisAlignment.start : MainAxisAlignment.center, children: [
              const SizedBox(width: 14),
              const Icon(Icons.account_circle_outlined, color: _green, size: 19),
              if (_menuExpanded) ...[const SizedBox(width: 8), Expanded(child: Text('@${widget.username}', overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 11)))],
              IconButton(constraints: const BoxConstraints.tightFor(width: 32, height: 32), padding: EdgeInsets.zero, visualDensity: VisualDensity.compact, tooltip: 'Sair', onPressed: () => widget.onLogout(), icon: const Icon(Icons.logout, size: 17)),
            ])),
          ]),
        ),
        Expanded(child: Column(children: [
          Container(height: 62, padding: const EdgeInsets.symmetric(horizontal: 24), decoration: const BoxDecoration(color: _page, border: Border(bottom: BorderSide(color: Color(0xFF293329)))), child: Row(children: [
            Text(module.title.toUpperCase(), style: const TextStyle(color: _green, letterSpacing: 1.6, fontWeight: FontWeight.bold, fontSize: 11)),
            const Spacer(),
            Text(_accountRole == 'team' ? 'PERFIL DE TIME' : 'PERFIL DE JOGADOR', style: TextStyle(color: Colors.grey.shade600, letterSpacing: 1.1, fontSize: 9)),
          ])),
          Expanded(child: _currentPage()),
        ])),
      ]),
    );
  }
}

class DashboardPage extends StatelessWidget {
  const DashboardPage({super.key, required this.username, required this.role, required this.onSelect});
  final String username;
  final String role;
  final ValueChanged<int> onSelect;

  @override
  Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(30), children: [
    Container(
      constraints: const BoxConstraints(minHeight: 220),
      padding: const EdgeInsets.all(26),
      decoration: BoxDecoration(gradient: const LinearGradient(colors: [Color(0xDD17291D), Color(0xAA0D1A14)], begin: Alignment.topLeft, end: Alignment.bottomRight), image: const DecorationImage(image: AssetImage('assets/rss-street-football-banner.jpg'), fit: BoxFit.cover, colorFilter: ColorFilter.mode(Color(0x66000000), BlendMode.darken)), border: Border.all(color: const Color(0x3355A63A)), borderRadius: BorderRadius.circular(12)),
      child: Row(children: [
        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisAlignment: MainAxisAlignment.center, children: [
          const Row(children: [Icon(Icons.circle, color: _green, size: 8), SizedBox(width: 8), Text('FUTEBOL DE RUA REALISTA', style: TextStyle(color: _green, fontSize: 9, fontWeight: FontWeight.bold, letterSpacing: 2))]),
          const SizedBox(height: 16),
          Text('BEM-VINDO,\n${username.toUpperCase()}.', style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w900, height: 1.05, letterSpacing: -0.5)),
          const SizedBox(height: 12),
          Text('A comunidade RSS no seu computador.', style: TextStyle(color: Colors.grey.shade300, fontSize: 13)),
        ])),
        const SizedBox(width: 20),
        SizedBox(width: 245, height: 155, child: CustomPaint(painter: _PitchPainter(), child: const Center(child: Text('⚽', style: TextStyle(fontSize: 30))))),
      ]),
    ),
    const SizedBox(height: 28),
    const Text('ÁREAS DA COMUNIDADE', style: TextStyle(color: _green, fontSize: 9, fontWeight: FontWeight.bold, letterSpacing: 2)),
    const SizedBox(height: 12),
    Wrap(spacing: 12, runSpacing: 12, children: [
      _LaunchCard(icon: Icons.person, title: 'Meu perfil', detail: role == 'team' ? 'Edite a identidade e as vagas do time.' : 'Edite seus dados de jogador.', onTap: () => onSelect(1)),
      _LaunchCard(icon: Icons.search, title: 'Pesquisa por', detail: 'Busque jogadores e times da comunidade.', onTap: () => onSelect(2)),
      _LaunchCard(icon: Icons.people, title: 'Amigos', detail: 'Pedidos e lista de amigos.', onTap: () => onSelect(3)),
      _LaunchCard(icon: Icons.shield_outlined, title: 'Times', detail: 'Pesquise equipes, elencos e vagas.', onTap: () => onSelect(4)),
      if (role == 'team') _LaunchCard(icon: Icons.groups_outlined, title: 'Elenco', detail: 'Veja e responda pedidos para entrar no time.', onTap: () => onSelect(5)),
      if (role == 'team') ...[
        _LaunchCard(icon: Icons.swap_horiz, title: 'Transferências', detail: 'Pesquise jogadores e envie convite de filiação.', onTap: () => onSelect(6)),
        _LaunchCard(icon: Icons.sports, title: 'Amistosos', detail: 'Partidas e resultados entre times.', onTap: () => onSelect(7)),
      ],
      _LaunchCard(icon: Icons.emoji_events_outlined, title: 'Campeonatos Oficiais', detail: 'Torneios da comunidade.', onTap: () => onSelect(8)),
      _LaunchCard(icon: Icons.leaderboard, title: 'Top BR', detail: 'Ranking e títulos.', onTap: () => onSelect(9)),
      _LaunchCard(icon: Icons.info_outline, title: 'Sobre o RSS', detail: 'Conheça amis, campeonatos, Top BR e equipes.', onTap: () => onSelect(15)),
    ]),
    const SizedBox(height: 20),
    const InfoBanner(text: 'Perfil, pesquisa, Amigos, Times, pedidos de elenco, campeonatos e Administração usam as rotas do app. Conversas e salas de teste aparecem em Amigos, mas ainda não enviam mensagens. Top BR e algumas áreas da navegação ainda são apenas informativas.'),
  ]);
}

class _PitchPainter extends CustomPainter {
  const _PitchPainter();
  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()..color = _green.withOpacity(0.42)..style = PaintingStyle.stroke..strokeWidth = 1;
    final rect = Rect.fromLTWH(3, 3, size.width - 6, size.height - 6);
    canvas.drawRRect(RRect.fromRectAndRadius(rect, const Radius.circular(5)), paint);
    canvas.drawLine(Offset(size.width / 2, 3), Offset(size.width / 2, size.height - 3), paint);
    canvas.drawCircle(Offset(size.width / 2, size.height / 2), 25, paint);
    canvas.drawRect(Rect.fromLTWH(3, size.height * .28, 24, size.height * .44), paint);
    canvas.drawRect(Rect.fromLTWH(size.width - 27, size.height * .28, 24, size.height * .44), paint);
  }
  @override
  bool shouldRepaint(covariant _PitchPainter oldDelegate) => false;
}

class ModulePreviewPage extends StatelessWidget {
  const ModulePreviewPage({super.key, required this.module});
  final _AppModule module;
  @override
  Widget build(BuildContext context) => Center(child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 680), child: Padding(padding: const EdgeInsets.all(28), child: Card(color: _panel, child: Padding(padding: const EdgeInsets.all(26), child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
    Icon(module.icon, color: _green, size: 34),
    const SizedBox(height: 18),
    Text(module.title, style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.bold)),
    const SizedBox(height: 8),
    Text(module.description, style: TextStyle(color: Colors.grey.shade300)),
    const SizedBox(height: 18),
    Text(module.details, style: TextStyle(color: Colors.grey.shade400, height: 1.6)),
    const SizedBox(height: 20),
    const InfoBanner(text: 'Esta área foi identificada no site do Drive, mas ainda não foi portada para o app. Não há dados simulados nem ações falsas nesta tela.'),
  ]))))));
}

class _LaunchCard extends StatelessWidget {
  const _LaunchCard({required this.icon, required this.title, required this.detail, required this.onTap});
  final IconData icon; final String title; final String detail; final VoidCallback onTap;
  @override
  Widget build(BuildContext context) => SizedBox(width: 260, child: Card(color: _panel, child: InkWell(borderRadius: BorderRadius.circular(12), onTap: onTap, child: Padding(padding: const EdgeInsets.all(20), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Icon(icon, color: _green), const SizedBox(height: 12), Text(title, style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 17)), const SizedBox(height: 5), Text(detail, style: TextStyle(color: Colors.grey.shade400))])))));
}

class ProfilePage extends StatefulWidget {
  const ProfilePage({super.key, required this.api});
  final ApiClient api;
  @override
  State<ProfilePage> createState() => _ProfilePageState();
}

class _ProfilePageState extends State<ProfilePage> {
  final _displayName = TextEditingController();
  final _gameName = TextEditingController();
  final _teamName = TextEditingController();
  final _region = TextEditingController();
  final _rosterLimit = TextEditingController(text: '8');
  final _bio = TextEditingController();
  final _goals = TextEditingController();
  final _assists = TextEditingController();
  final _saves = TextEditingController();
  String _role = 'player';
  String _position = '';
  String _platform = '';
  String _accent = 'green';
  List<String> _openPositions = [];
  List<Map<String, dynamic>> _teams = [];
  Set<String> _ofcIds = {};
  Map<String, String> _initialStats = {};
  PlatformFile? _avatarFile, _bannerFile, _proofFile;
  Uint8List? _avatarBytes, _bannerBytes, _proofBytes;
  bool _loading = true;
  bool _saving = false;
  String? _notice;
  String? _error;
  static const positions = ['GK', 'Finalizador', 'Assistente', 'Skiller'];
  static const platforms = ['PC', 'Console', 'Mobile'];
  static const themes = <String, Color>{'green': Color(0xFFC9F36A), 'amber': Color(0xFFFFC15A), 'blue': Color(0xFF73C8FF), 'purple': Color(0xFFC39BFF)};

  @override
  void initState() { super.initState(); _load(); }
  @override
  void dispose() { _displayName.dispose(); _gameName.dispose(); _teamName.dispose(); _region.dispose(); _rosterLimit.dispose(); _bio.dispose(); _goals.dispose(); _assists.dispose(); _saves.dispose(); super.dispose(); }

  Future<PlatformFile?> _pickImage() async {
    final result = await FilePicker.platform.pickFiles(type: FileType.image, withData: true);
    if (result == null || result.files.isEmpty) return null;
    final file = result.files.first;
    if (file.bytes == null || file.bytes!.isEmpty) throw const ApiException('Não consegui abrir essa imagem.');
    if (file.bytes!.length > 5 * 1024 * 1024) throw const ApiException('A imagem precisa ter até 5 MB.');
    return file;
  }

  Future<void> _load() async {
    try {
      final data = await widget.api.send('GET', '/me/profile');
      final profile = data['profile'] as Map<String, dynamic>;
      _role = profile['role']?.toString() ?? 'player';
      _displayName.text = profile['roblox_alias']?.toString().isNotEmpty == true ? profile['roblox_alias'].toString() : (profile['display_name']?.toString() ?? '');
      _gameName.text = profile['game_username']?.toString() ?? '';
      _teamName.text = profile['team_name']?.toString() ?? '';
      _region.text = profile['region']?.toString() ?? '';
      _rosterLimit.text = profile['roster_limit']?.toString() ?? '8';
      _bio.text = profile['bio']?.toString() ?? '';
      _position = profile['position']?.toString() ?? '';
      _platform = profile['platform']?.toString() ?? '';
      _accent = profile['accent_color']?.toString() ?? 'green';
      _openPositions = (profile['open_positions'] as List<dynamic>? ?? []).map((e) => e.toString()).toList();
      _teams = (profile['teams'] as List<dynamic>? ?? []).whereType<Map<String, dynamic>>().toList();
      _ofcIds = (profile['ofc_team_ids'] as List<dynamic>? ?? []).map((e) => e.toString()).toSet();
      _goals.text = profile['stats_goals']?.toString() ?? '';
      _assists.text = profile['stats_assists']?.toString() ?? '';
      _saves.text = profile['stats_saves']?.toString() ?? '';
      _initialStats = {'stats_goals': _goals.text, 'stats_assists': _assists.text, 'stats_saves': _saves.text};
      final media = <String, String>{'avatar': profile['avatar_url']?.toString() ?? '', 'banner': profile['banner_url']?.toString() ?? '', 'proof': profile['proof_url']?.toString() ?? ''};
      final loaded = await Future.wait(media.entries.where((e) => e.value.isNotEmpty).map((e) async => MapEntry(e.key, await widget.api.getBytes(e.value))));
      for (final entry in loaded) { if (entry.key == 'avatar') _avatarBytes = entry.value; if (entry.key == 'banner') _bannerBytes = entry.value; if (entry.key == 'proof') _proofBytes = entry.value; }
    } catch (e) { _error = e.toString(); }
    if (mounted) setState(() => _loading = false);
  }

  Future<void> _choose(String kind) async {
    try {
      final file = await _pickImage();
      if (file == null || !mounted) return;
      setState(() { if (kind == 'avatar') { _avatarFile = file; _avatarBytes = file.bytes; } else if (kind == 'banner') { _bannerFile = file; _bannerBytes = file.bytes; } else { _proofFile = file; _proofBytes = file.bytes; _hasProof = true; } _error = null; });
    } catch (e) { if (mounted) setState(() => _error = e.toString()); }
  }

  Future<void> _save() async {
    setState(() { _saving = true; _notice = null; _error = null; });
    try {
      final fields = <String, String>{
        'bio': _bio.text.trim(), 'accent_color': _accent,
      };
      if (_role == 'team') {
        fields.addAll({'team_name': _teamName.text.trim(), 'region': _region.text.trim(), 'open_positions': jsonEncode(_openPositions), 'roster_limit': _rosterLimit.text.trim()});
      } else {
        fields.addAll({'roblox_alias': _displayName.text.trim(), 'game_username': _gameName.text.trim(), 'position': _position, 'platform': _platform, 'ofc_team_ids': jsonEncode(_ofcIds.toList())});
        final currentStats = {'stats_goals': _goals.text.trim(), 'stats_assists': _assists.text.trim(), 'stats_saves': _saves.text.trim()};
        final changed = currentStats.entries.any((e) => e.value != (_initialStats[e.key] ?? ''));
        if (changed || _proofFile != null) {
          if (_goals.text.trim().isEmpty || _assists.text.trim().isEmpty || _saves.text.trim().isEmpty || _proofFile == null) {
            throw const ApiException('Para atualizar as estatísticas, preencha os três números e anexe uma foto de comprovação.');
          }
          fields.addAll(currentStats);
        }
      }
      final files = <String, PlatformFile>{};
      if (_avatarFile != null) files['avatar'] = _avatarFile!;
      if (_bannerFile != null) files['banner'] = _bannerFile!;
      if (_proofFile != null) files['proof'] = _proofFile!;
      await widget.api.sendMultipart('/me/profile', fields: fields, files: files);
      _initialStats = {'stats_goals': _goals.text.trim(), 'stats_assists': _assists.text.trim(), 'stats_saves': _saves.text.trim()};
      _avatarFile = null; _bannerFile = null; _proofFile = null;
      _notice = 'Perfil salvo. As imagens e os dados já estão no servidor.';
    } catch (e) { _error = e.toString(); }
    if (mounted) setState(() => _saving = false);
  }

  Widget _imagePreview(Uint8List? bytes, {required double height, required bool banner}) {
    if (bytes != null) return ClipRRect(borderRadius: BorderRadius.circular(14), child: Image.memory(bytes, height: height, width: double.infinity, fit: BoxFit.cover));
    if (banner) return ClipRRect(borderRadius: BorderRadius.circular(14), child: Image.asset('assets/rss-street-football-banner.jpg', height: height, width: double.infinity, fit: BoxFit.cover));
    return CircleAvatar(radius: 42, backgroundColor: const Color(0xFF203328), child: Icon(_role == 'team' ? Icons.shield_outlined : Icons.person_outline, size: 38, color: themes[_accent]));
  }

  Widget _uploadTile(String title, String hint, String kind, Uint8List? bytes, {bool banner = false}) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
    if (banner) _imagePreview(bytes, height: 150, banner: true) else Center(child: _imagePreview(bytes, height: 84, banner: false)),
    const SizedBox(height: 8),
    OutlinedButton.icon(onPressed: () => _choose(kind), icon: const Icon(Icons.add_photo_alternate_outlined), label: Text(bytes == null ? title : 'Trocar $title')),
    Text(hint, textAlign: TextAlign.center, style: TextStyle(color: Colors.grey.shade500, fontSize: 11)),
  ]);

  @override
  Widget build(BuildContext context) {
    if (_loading) return const Center(child: CircularProgressIndicator());
    final team = _role == 'team';
    final accent = themes[_accent] ?? _green;
    return ListView(padding: const EdgeInsets.all(26), children: [
      Container(height: 210, decoration: BoxDecoration(borderRadius: BorderRadius.circular(22), image: DecorationImage(image: _bannerBytes == null ? const AssetImage('assets/rss-street-football-banner.jpg') : MemoryImage(_bannerBytes!) as ImageProvider, fit: BoxFit.cover)), child: Container(decoration: BoxDecoration(borderRadius: BorderRadius.circular(22), gradient: LinearGradient(colors: [Colors.black.withOpacity(.8), Colors.transparent], begin: Alignment.centerLeft, end: Alignment.centerRight)), padding: const EdgeInsets.all(22), alignment: Alignment.bottomLeft, child: Text(team ? 'IDENTIDADE DO TIME' : 'SUA IDENTIDADE NA QUADRA', style: TextStyle(color: accent, letterSpacing: 2, fontWeight: FontWeight.w900)))),
      const SizedBox(height: 14),
      Text(team ? 'Perfil do time' : 'Seu perfil', style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w900)),
      Text('Foto, banner, tema e informações da comunidade.', style: TextStyle(color: Colors.grey.shade400)),
      const SizedBox(height: 20),
      Align(alignment: Alignment.topLeft, child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 820), child: Card(color: _panel, child: Padding(padding: const EdgeInsets.all(22), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Text('IDENTIDADE VISUAL', style: TextStyle(color: accent, fontWeight: FontWeight.bold, letterSpacing: 1.5)),
        const SizedBox(height: 12),
        Wrap(spacing: 22, runSpacing: 16, alignment: WrapAlignment.spaceAround, children: [SizedBox(width: 190, child: _uploadTile('foto de perfil', 'PNG, JPG ou WebP · até 5 MB', 'avatar', _avatarBytes)), SizedBox(width: 420, child: _uploadTile('banner da galeria ou arquivos', 'Escolha qualquer imagem do dispositivo · até 5 MB', 'banner', _bannerBytes, banner: true))]),
        const SizedBox(height: 22),
        const Text('TEMA DO PERFIL'), const SizedBox(height: 8),
        Wrap(spacing: 8, children: themes.entries.map((e) => ChoiceChip(label: Text(e.key == 'green' ? 'Verde RSS' : e.key == 'amber' ? 'Âmbar' : e.key == 'blue' ? 'Azul' : 'Roxo'), selected: _accent == e.key, selectedColor: e.value.withOpacity(.22), onSelected: (_) => setState(() => _accent = e.key))).toList()),
        const Divider(height: 30),
        if (team) ...[
          TextField(controller: _teamName, maxLength: 32, decoration: const InputDecoration(labelText: 'Nome do time', prefixIcon: Icon(Icons.shield_outlined))),
          TextField(controller: _region, maxLength: 48, decoration: const InputDecoration(labelText: 'Cidade / região', prefixIcon: Icon(Icons.location_on_outlined))),
          TextField(controller: _rosterLimit, maxLength: 2, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Tamanho máximo do elenco', helperText: 'De 1 a 40 jogadores; usado para fechar pedidos quando o time lotar.')),
          const SizedBox(height: 14),
          Text('VAGAS ABERTAS', style: TextStyle(color: accent, fontWeight: FontWeight.bold, letterSpacing: 1.2)),
          Wrap(spacing: 8, children: positions.map((position) => FilterChip(label: Text(position), selected: _openPositions.contains(position), onSelected: (value) => setState(() { if (value) { _openPositions.add(position); } else { _openPositions.remove(position); } }))).toList()),
        ] else ...[
          TextField(controller: _displayName, maxLength: 32, decoration: const InputDecoration(labelText: 'Apelido de exibição', prefixIcon: Icon(Icons.badge_outlined), helperText: 'Como um nome de exibição do Roblox: aparece no app, sem mudar sua conta Roblox.')),
          TextField(controller: _gameName, maxLength: 20, decoration: const InputDecoration(labelText: 'Nick do Roblox', prefixIcon: Icon(Icons.sports_soccer), helperText: 'O nome da sua conta no jogo.')),
          const SizedBox(height: 10),
          DropdownButtonFormField<String>(value: _position.isEmpty ? null : _position, decoration: const InputDecoration(labelText: 'Posição no RSS'), items: positions.map((v) => DropdownMenuItem(value: v, child: Text(v))).toList(), onChanged: (v) => setState(() => _position = v ?? '')),
          const SizedBox(height: 10),
          DropdownButtonFormField<String>(value: _platform.isEmpty ? null : _platform, decoration: const InputDecoration(labelText: 'Plataforma'), items: platforms.map((v) => DropdownMenuItem(value: v, child: Text(v))).toList(), onChanged: (v) => setState(() => _platform = v ?? '')),
          const SizedBox(height: 14),
          TextField(controller: _goals, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Gols')),
          TextField(controller: _assists, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Assistências')),
          TextField(controller: _saves, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Defesas / saves')),
          const SizedBox(height: 8),
          _uploadTile('foto da cartinha do jogador', 'Anexe a cartinha do RSS para comprovar os números · até 5 MB', 'proof', _proofBytes),
          const SizedBox(height: 12),
          if (_teams.isNotEmpty) ...[
            Text('MEUS TIMES · ATÉ 3 OFC; OS DEMAIS FICAM MULTI', style: TextStyle(color: accent, fontWeight: FontWeight.bold, letterSpacing: .8)),
            ..._teams.map((t) { final id = t['user_id']?.toString() ?? ''; final official = _ofcIds.contains(id); return CheckboxListTile(value: official, title: Text(t['team_name']?.toString() ?? 'Time'), subtitle: Text(official ? 'OFC' : 'Multi'), onChanged: (value) { setState(() { if (value == true) { if (_ofcIds.length >= 3) { _error = 'Você pode marcar até três times como OFC.'; } else { _ofcIds.add(id); _error = null; } } else { _ofcIds.remove(id); } }); }); }),
          ],
        ],
        const SizedBox(height: 14),
        TextField(controller: _bio, maxLength: 240, maxLines: 3, decoration: InputDecoration(labelText: team ? 'Sobre o time' : 'Bio')),
        if (_notice != null) Padding(padding: const EdgeInsets.symmetric(vertical: 10), child: Text(_notice!, style: const TextStyle(color: _green))),
        if (_error != null) Padding(padding: const EdgeInsets.symmetric(vertical: 10), child: Text(_error!, style: const TextStyle(color: Colors.orangeAccent))),
        const SizedBox(height: 10),
        FilledButton.icon(onPressed: _saving ? null : _save, icon: const Icon(Icons.save_outlined), label: Text(_saving ? 'Salvando...' : 'Salvar perfil')),
      ]))))),
    ]);
  }
}

class CommunitySearchPage extends StatefulWidget {
  const CommunitySearchPage({super.key, required this.api, required this.initialType, required this.accountRole});
  final ApiClient api;
  final String initialType;
  final String accountRole;
  @override
  State<CommunitySearchPage> createState() => _CommunitySearchPageState();
}

class _CommunitySearchPageState extends State<CommunitySearchPage> {
  final _query = TextEditingController();
  List<Map<String, dynamic>> _results = [];
  late String _type = widget.initialType;
  bool _busy = false;
  String? _error;
  final Set<String> _requestedIds = {};
  final Set<String> _joinRequestedIds = {};

  @override
  void initState() {
    super.initState();
    if (_type == 'team') _search();
  }

  Future<void> _addFriend(Map<String, dynamic> profile) async {
    final id = profile['user_id']?.toString() ?? '';
    try {
      final response = await widget.api.send('POST', '/friends/requests', body: {'username': profile['username']?.toString() ?? ''});
      if (!mounted) return;
      setState(() => _requestedIds.add(id));
      final accepted = response['accepted'] == true;
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(accepted ? 'Pedido recíproco aceito. Vocês agora são amigos.' : 'Pedido enviado; a resposta aparecerá em Avisos.')));
    } catch (e) { if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.toString()))); }
  }

  Future<void> _search() async {
    final q = _query.text.trim();
    if (q.length < 2 && !(q.isEmpty && _type == 'team')) { setState(() => _error = 'Digite pelo menos dois caracteres.'); return; }
    setState(() { _busy = true; _error = null; });
    try {
      final params = <String, String>{'type': _type};
      if (q.isNotEmpty) params['q'] = q;
      final result = await widget.api.send('GET', '/profiles?${Uri(queryParameters: params).query}');
      _results = (result['profiles'] as List<dynamic>? ?? []).whereType<Map<String, dynamic>>().toList();
      _joinRequestedIds.clear();
      if (_type == 'team' && widget.accountRole == 'player') {
        final mine = await widget.api.send('GET', '/teams/join-requests/mine');
        for (final item in (mine['requests'] as List<dynamic>? ?? []).whereType<Map<String, dynamic>>()) {
          final id = item['team_id']?.toString();
          if (id != null) _joinRequestedIds.add(id);
        }
      }
    } catch (e) { _error = e.toString(); }
    if (mounted) setState(() => _busy = false);
  }

  Future<void> _requestTeamJoin(Map<String, dynamic> team) async {
    final id = team['user_id']?.toString() ?? '';
    try {
      final result = await widget.api.send('POST', '/teams/$id/join-requests');
      if (!mounted) return;
      setState(() => _joinRequestedIds.add(id));
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(result['delivery'] == 'immediate' ? 'Pedido enviado; o dono do time receberá o aviso agora.' : 'Pedido enviado e guardado até o dono entrar no app.')));
    } catch (e) { if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.toString()))); }
  }

  void _open(Map<String, dynamic> profile) {
    Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => ProfileDetailPage(api: widget.api, userId: profile['user_id']?.toString() ?? '')));
  }

  Widget _resultCard(Map<String, dynamic> p) {
    final isTeam = p['role'] == 'team';
    final title = (p['team_name']?.toString().isNotEmpty == true) ? p['team_name'].toString() : (p['display_name']?.toString() ?? p['username']?.toString() ?? 'Perfil');
    final subtitle = isTeam
        ? '${p['region'] ?? 'Região não informada'} · ${_teamAgeLabel(p['team_age_days'])} · ${p['roster_count'] ?? 0}/${p['roster_limit'] ?? 8} no elenco'
        : '@${p['game_username'] ?? 'nick pendente'} · ${p['position'] ?? 'Posição pendente'} · ${p['platform'] ?? 'Plataforma pendente'}';
    final vacancies = (p['open_positions'] as List<dynamic>? ?? []).join(' · ');
    return Card(
      color: _panel,
      child: InkWell(
        onTap: () => _open(p),
        borderRadius: BorderRadius.circular(14),
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: Row(children: [
            RemoteAvatar(api: widget.api, url: p['avatar_url']?.toString() ?? '', fallback: isTeam ? Icons.shield_outlined : Icons.person_outline, radius: 27),
            const SizedBox(width: 12),
            Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(title, style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 16)),
              Text(subtitle, style: TextStyle(color: Colors.grey.shade400)),
              if (isTeam) Text(vacancies.isEmpty ? 'Sem vagas anunciadas' : 'Vagas: $vacancies', style: TextStyle(color: Colors.amber.shade200, fontSize: 12)),
              if (isTeam) Text(p['is_full'] == true ? 'ELENCO CHEIO' : 'Recebendo pedidos de entrada', style: TextStyle(color: p['is_full'] == true ? Colors.redAccent : _green, fontSize: 10, fontWeight: FontWeight.bold)),
            ])),
            if (!isTeam) IconButton(tooltip: _requestedIds.contains(p['user_id']?.toString()) ? 'Pedido enviado' : 'Adicionar amigo', onPressed: _requestedIds.contains(p['user_id']?.toString()) ? null : () => _addFriend(p), icon: Icon(_requestedIds.contains(p['user_id']?.toString()) ? Icons.check_circle_outline : Icons.person_add_alt_1, color: _green)),
            if (isTeam && widget.accountRole == 'player') OutlinedButton.icon(onPressed: p['is_full'] == true || _joinRequestedIds.contains(p['user_id']?.toString()) ? null : () => _requestTeamJoin(p), icon: Icon(p['is_full'] == true ? Icons.group_off_outlined : _joinRequestedIds.contains(p['user_id']?.toString()) ? Icons.check_circle_outline : Icons.group_add_outlined, size: 16), label: Text(p['is_full'] == true ? 'Elenco cheio' : _joinRequestedIds.contains(p['user_id']?.toString()) ? 'Pedido enviado' : 'Pedir entrada')),
            const Icon(Icons.chevron_right), 
          ]),
        ),
      ),
    );
  }

  @override
  void dispose() { _query.dispose(); super.dispose(); }

  @override
  Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(26), children: [
    Text(_type == 'team' ? 'Times da comunidade' : 'Pesquisa por', style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w900)),
    Text(_type == 'team' ? 'Clubes cadastrados sugeridos aleatoriamente. Pesquise um time específico ou peça para entrar se houver vaga.' : 'Encontre jogadores e times, confira posições, elenco e vagas.', style: TextStyle(color: Colors.grey.shade400)),
    const SizedBox(height: 14),
    SegmentedButton<String>(
      segments: const [
        ButtonSegment(value: 'all', label: Text('Tudo'), icon: Icon(Icons.search)),
        ButtonSegment(value: 'player', label: Text('Jogadores'), icon: Icon(Icons.person_outline)),
        ButtonSegment(value: 'team', label: Text('Times'), icon: Icon(Icons.shield_outlined)),
      ],
      selected: {_type},
      onSelectionChanged: (v) { setState(() => _type = v.first); if (_query.text.trim().length >= 2 || (v.first == 'team' && _query.text.trim().isEmpty)) _search(); },
    ),
    const SizedBox(height: 12),
    Row(children: [
      Expanded(child: TextField(controller: _query, onSubmitted: (_) => _search(), decoration: const InputDecoration(labelText: 'Nome, nick, posição ou região', prefixIcon: Icon(Icons.search)))),
      const SizedBox(width: 10),
      FilledButton(onPressed: _busy ? null : _search, child: const Text('Buscar')),
    ]),
    if (_error != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, style: const TextStyle(color: Colors.orangeAccent))),
    if (_busy) const Padding(padding: EdgeInsets.all(18), child: Center(child: CircularProgressIndicator())),
    const SizedBox(height: 12),
    if (!_busy && _results.isEmpty) const InfoBanner(text: 'Digite um nome ou nick para pesquisar perfis e equipes.'),
    ..._results.map(_resultCard),
  ]);
}

class RemoteAvatar extends StatefulWidget {
  const RemoteAvatar({super.key, required this.api, required this.url, required this.fallback, this.radius = 40});
  final ApiClient api;
  final String url;
  final IconData fallback;
  final double radius;
  @override
  State<RemoteAvatar> createState() => _RemoteAvatarState();
}

class _RemoteAvatarState extends State<RemoteAvatar> {
  Future<Uint8List?>? _image;
  @override
  void initState() { super.initState(); _load(); }
  @override
  void didUpdateWidget(covariant RemoteAvatar oldWidget) { super.didUpdateWidget(oldWidget); if (oldWidget.url != widget.url) _load(); }
  void _load() { _image = widget.url.isEmpty ? Future<Uint8List?>.value(null) : widget.api.getBytes(widget.url).then<Uint8List?>((value) => value).catchError((_) => null); }
  @override
  Widget build(BuildContext context) => FutureBuilder<Uint8List?>(
    future: _image,
    builder: (context, snapshot) {
      final bytes = snapshot.data;
      return CircleAvatar(radius: widget.radius, backgroundColor: const Color(0xFF203328), backgroundImage: bytes == null ? null : MemoryImage(bytes), child: bytes == null ? Icon(widget.fallback, color: _green) : null);
    },
  );
}

class ProfileDetailPage extends StatefulWidget {
  const ProfileDetailPage({super.key, required this.api, required this.userId});
  final ApiClient api;
  final String userId;
  @override
  State<ProfileDetailPage> createState() => _ProfileDetailPageState();
}

class _ProfileDetailPageState extends State<ProfileDetailPage> {
  Map<String, dynamic>? _profile;
  String? _error;
  String _viewerRole = '';
  String _viewerId = '';
  bool _loading = true;
  bool _joinRequested = false;
  bool _sending = false;

  @override
  void initState() { super.initState(); _load(); }
  Future<void> _load() async {
    try {
      final results = await Future.wait([widget.api.send('GET', '/profiles/${widget.userId}'), widget.api.send('GET', '/me/profile')]);
      _profile = results[0]['profile'] as Map<String, dynamic>?;
      final viewer = results[1]['profile'] as Map<String, dynamic>? ?? {};
      _viewerRole = viewer['role']?.toString() ?? '';
      _viewerId = viewer['user_id']?.toString() ?? '';
    } catch (e) { _error = e.toString(); }
    if (mounted) setState(() => _loading = false);
  }

  Future<void> _requestJoin() async {
    setState(() { _sending = true; _error = null; });
    try {
      await widget.api.send('POST', '/teams/${widget.userId}/join-requests');
      _joinRequested = true;
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Pedido enviado. O time responderá em Avisos.')));
    } catch (e) { _error = e.toString(); }
    if (mounted) setState(() => _sending = false);
  }

  Future<void> _submitReport() async {
    final controller = TextEditingController();
    final reason = await showDialog<String>(context: context, builder: (dialogContext) => AlertDialog(
      title: const Text('Denunciar perfil'),
      content: TextField(controller: controller, minLines: 3, maxLines: 5, maxLength: 1000, decoration: const InputDecoration(labelText: 'Explique o que aconteceu')),
      actions: [TextButton(onPressed: () => Navigator.pop(dialogContext), child: const Text('Cancelar')), FilledButton(onPressed: () => Navigator.pop(dialogContext, controller.text.trim()), child: const Text('Enviar'))],
    ));
    controller.dispose();
    if (reason == null || reason.length < 8) return;
    try {
      await widget.api.send('POST', '/reports', body: {'target_user_id': widget.userId, 'category': 'perfil', 'reason': reason});
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Denúncia encaminhada para revisão administrativa.')));
    } catch (e) { if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.toString()))); }
  }

  Widget _statsCard(Map<String, dynamic> p) => Card(
    color: _panel,
    child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const Text('ESTATÍSTICAS', style: TextStyle(color: _green, fontWeight: FontWeight.bold)),
        const SizedBox(height: 10),
        Wrap(spacing: 20, children: [
          Text('⚽ ${p['stats_goals'] ?? '—'} gols'),
          Text('◉ ${p['stats_assists'] ?? '—'} assist.'),
          Text('🧤 ${p['stats_saves'] ?? '—'} defesas'),
        ]),
      ]),
    ),
  );

  Widget _playerTeams(Map<String, dynamic> p) => Card(
    color: _panel,
    child: Column(children: [
      const ListTile(title: Text('Times')),
      ...(p['teams'] as List<dynamic>).whereType<Map<String, dynamic>>().map((t) => ListTile(
        leading: const Icon(Icons.shield_outlined, color: _green),
        title: Text(t['team_name']?.toString() ?? 'Time'),
        trailing: Text((t['membership_type']?.toString() ?? 'multi').toUpperCase()),
      )),
    ]),
  );

  Widget _teamRoster(Map<String, dynamic> p) => Card(
    color: _panel,
    child: Column(children: [
      ListTile(title: Text('Elenco · ${p['roster_count'] ?? 0}')),
      ...(p['roster'] as List<dynamic>? ?? []).whereType<Map<String, dynamic>>().map((member) => ListTile(
        leading: RemoteAvatar(api: widget.api, url: member['avatar_url']?.toString() ?? '', fallback: Icons.person_outline, radius: 18),
        title: Text(member['display_name']?.toString() ?? member['username']?.toString() ?? 'Jogador'),
        subtitle: Text('${member['position'] ?? ''} · ${member['platform'] ?? ''}'),
      )),
    ]),
  );

  @override
  Widget build(BuildContext context) {
    if (_loading) return const Scaffold(body: Center(child: CircularProgressIndicator()));
    final p = _profile;
    if (p == null) return Scaffold(appBar: AppBar(), body: Center(child: Text(_error ?? 'Perfil indisponível.')));
    final team = p['role'] == 'team';
    final accent = _ProfilePageState.themes[p['accent_color']] ?? _green;
    final details = <Widget>[];
    if ((p['bio']?.toString() ?? '').isNotEmpty) details.add(Card(color: _panel, child: Padding(padding: const EdgeInsets.all(16), child: Text(p['bio'].toString()))));
    if (!team) {
      details.add(_statsCard(p));
      if (p['proof_url']?.toString().isNotEmpty == true) {
        details.add(Card(color: _panel, child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          const ListTile(title: Text('Comprovação das estatísticas'), subtitle: Text('Imagem enviada pelo jogador; não é verificada automaticamente.')),
          AuthImage(api: widget.api, url: p['proof_url'].toString(), height: 260),
        ])));
      }
      if ((p['teams'] as List<dynamic>? ?? []).isNotEmpty) details.add(_playerTeams(p));
    } else {
      final positions = (p['open_positions'] as List<dynamic>? ?? []).join(' · ');
      details.add(Card(color: _panel, child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const ListTile(title: Text('Vagas abertas')),
        Padding(padding: const EdgeInsets.fromLTRB(16, 0, 16, 16), child: Text(positions.isEmpty ? 'Nenhuma vaga anunciada' : positions)),
      ])));
      details.add(_teamRoster(p));
      if (_viewerRole == 'player') {
        final full = p['is_full'] == true;
        details.add(Card(color: _panel, child: Padding(padding: const EdgeInsets.all(16), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(full ? 'O elenco atingiu o limite de ${p['roster_limit'] ?? 8} jogadores.' : 'Elenco: ${p['roster_count'] ?? 0}/${p['roster_limit'] ?? 8}. Você pode pedir para entrar.', style: TextStyle(color: Colors.grey.shade300)),
          const SizedBox(height: 10),
          FilledButton.icon(onPressed: full || _joinRequested || _sending ? null : _requestJoin, icon: const Icon(Icons.group_add_outlined), label: Text(_sending ? 'Enviando...' : _joinRequested ? 'Pedido enviado' : full ? 'Elenco cheio' : 'Pedir para entrar no time')),
        ]))));
      }
    }
    if (_viewerId != widget.userId) details.add(Align(alignment: Alignment.centerRight, child: TextButton.icon(onPressed: _submitReport, icon: const Icon(Icons.flag_outlined), label: const Text('Denunciar perfil'))));
    final banner = p['banner_url']?.toString() ?? '';
    return Scaffold(
      appBar: AppBar(title: Text(team ? 'Perfil do time' : 'Perfil do jogador')),
      body: ListView(padding: const EdgeInsets.all(22), children: [
        Stack(alignment: Alignment.bottomLeft, children: [
          ClipRRect(borderRadius: BorderRadius.circular(20), child: banner.isNotEmpty ? AuthImage(api: widget.api, url: banner, height: 190) : Image.asset('assets/rss-street-football-banner.jpg', height: 190, width: double.infinity, fit: BoxFit.cover)),
          Padding(padding: const EdgeInsets.all(16), child: RemoteAvatar(api: widget.api, url: p['avatar_url']?.toString() ?? '', fallback: team ? Icons.shield_outlined : Icons.person_outline, radius: 42)),
        ]),
        const SizedBox(height: 14),
        Text(team ? p['team_name']?.toString() ?? 'Time' : p['display_name']?.toString() ?? 'Jogador', style: Theme.of(context).textTheme.headlineMedium?.copyWith(color: accent, fontWeight: FontWeight.w900)),
        if (team)
          Text('${p['region'] ?? 'Região não informada'} · ${_teamAgeLabel(p['team_age_days'])} de equipe', style: TextStyle(color: Colors.grey.shade400))
        else
          Text('@${p['game_username'] ?? ''} · ${p['position'] ?? 'Posição não informada'} · ${p['platform'] ?? ''}', style: TextStyle(color: Colors.grey.shade400)),
        ...details,
      ]),
    );
  }
}

class AuthImage extends StatefulWidget {
  const AuthImage({super.key, required this.api, required this.url, required this.height});
  final ApiClient api;
  final String url;
  final double height;
  @override
  State<AuthImage> createState() => _AuthImageState();
}
class _AuthImageState extends State<AuthImage> {
  late Future<Uint8List> _image;
  @override
  void initState() { super.initState(); _image = widget.api.getBytes(widget.url); }
  @override
  Widget build(BuildContext context) => FutureBuilder<Uint8List>(
    future: _image,
    builder: (context, snapshot) => snapshot.hasData
        ? Image.memory(snapshot.data!, height: widget.height, width: double.infinity, fit: BoxFit.cover)
        : SizedBox(height: widget.height, child: const Center(child: Icon(Icons.image_outlined))),
  );
}

class FriendsPage extends StatefulWidget {
  const FriendsPage({super.key, required this.api});
  final ApiClient api;
  @override
  State<FriendsPage> createState() => _FriendsPageState();
}

class _FriendsPageState extends State<FriendsPage> {
  List<Map<String, dynamic>> _friends = [];
  List<Map<String, dynamic>> _chats = [];
  String _view = 'friends';
  bool _busy = true;
  String? _error;
  @override
  void initState() { super.initState(); _load(); }

  Future<void> _load() async {
    setState(() { _busy = true; _error = null; });
    try {
      final results = await Future.wait([widget.api.send('GET', '/friends'), widget.api.send('GET', '/chats')]);
      _friends = (results[0]['friends'] as List<dynamic>? ?? []).whereType<Map<String, dynamic>>().toList();
      _chats = (results[1]['chats'] as List<dynamic>? ?? []).whereType<Map<String, dynamic>>().toList();
    } catch (e) { _error = e.toString(); }
    if (mounted) setState(() => _busy = false);
  }

  Future<void> _openFriendChat(Map<String, dynamic> friend) async {
    try {
      final result = await widget.api.send('POST', '/friends/${friend['id']}/chat');
      if (!mounted) return;
      Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => ChatThreadPage(api: widget.api, threadId: result['thread_id'].toString(), title: friend['display_name']?.toString() ?? friend['username']?.toString() ?? 'Amigo', kind: 'friend')));
      await _load();
    } catch (e) { if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.toString()))); }
  }

  Future<void> _inviteToPlay(Map<String, dynamic> friend) async {
    try {
      final result = await widget.api.send('POST', '/friends/${friend['id']}/game-invites');
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(result['delivery'] == 'immediate' ? 'Convite entregue agora.' : 'Convite salvo; chega quando seu amigo abrir o app.')));
    } catch (e) { if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(e.toString()))); }
  }

  Widget _friendTile(Map<String, dynamic> friend) => Card(color: _panel, child: ListTile(
    leading: Stack(clipBehavior: Clip.none, children: [
      RemoteAvatar(api: widget.api, url: friend['avatar_url']?.toString() ?? '', fallback: Icons.person_outline, radius: 22),
      Positioned(right: -1, bottom: -1, child: Icon(Icons.circle, size: 11, color: friend['online'] == true ? _green : Colors.grey)),
    ]),
    title: Text(friend['display_name']?.toString() ?? friend['username']?.toString() ?? 'Jogador'),
    subtitle: Text(friend['online'] == true ? 'Online' : 'Offline'),
    trailing: Wrap(spacing: 0, children: [
      IconButton(tooltip: 'Conversar', onPressed: () => _openFriendChat(friend), icon: const Icon(Icons.chat_bubble_outline)),
      IconButton(tooltip: 'Ver perfil', onPressed: () => Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => ProfileDetailPage(api: widget.api, userId: friend['id']?.toString() ?? ''))), icon: const Icon(Icons.account_circle_outlined)),
      IconButton(tooltip: 'Convidar para jogar agora', onPressed: () => _inviteToPlay(friend), icon: const Icon(Icons.sports_soccer)),
    ]),
  ));

  @override
  Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(26), children: [
    Text('Amigos', style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w900)),
    const SizedBox(height: 6),
    Text('Pedidos de amizade são respondidos em Avisos. Conversas, perfis e convites para jogar ficam reunidos aqui.', style: TextStyle(color: Colors.grey.shade400)),
    const SizedBox(height: 14),
    SegmentedButton<String>(segments: const [ButtonSegment(value: 'friends', label: Text('Amigos'), icon: Icon(Icons.people_outline)), ButtonSegment(value: 'chats', label: Text('Conversas'), icon: Icon(Icons.chat_bubble_outline))], selected: {_view}, onSelectionChanged: (value) => setState(() => _view = value.first)),
    if (_error != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, style: const TextStyle(color: Colors.orangeAccent))),
    if (_busy) const Padding(padding: EdgeInsets.all(18), child: Center(child: CircularProgressIndicator())),
    if (_view == 'friends') ...[
      const SizedBox(height: 16),
      Text('MINHA LISTA', style: TextStyle(color: Colors.grey.shade400, fontSize: 10, fontWeight: FontWeight.bold, letterSpacing: 1.5)),
      if (!_busy && _friends.isEmpty) const Padding(padding: EdgeInsets.only(top: 14), child: InfoBanner(text: 'Sua lista está vazia. Pesquise uma pessoa e toque em “Adicionar amigo”; o pedido chegará em Avisos.')),
      ..._friends.map(_friendTile),
    ] else ...[
      const SizedBox(height: 16),
      Text('CONVERSAS E TESTES', style: TextStyle(color: Colors.grey.shade400, fontSize: 10, fontWeight: FontWeight.bold, letterSpacing: 1.5)),
      if (!_busy && _chats.isEmpty) const Padding(padding: EdgeInsets.only(top: 14), child: InfoBanner(text: 'As conversas com amigos e os chats de teste aprovados pelos times vão aparecer aqui.')),
      ..._chats.map((chat) {
        final other = chat['other_user'] as Map<String, dynamic>? ?? {};
        return Card(color: _panel, child: ListTile(
          leading: Icon(chat['kind'] == 'trial' ? Icons.sports_soccer : Icons.chat_bubble_outline, color: _green),
          title: Text(other['display_name']?.toString() ?? other['username']?.toString() ?? 'Conversa'),
          subtitle: Text(chat['kind'] == 'trial' ? 'Conversa de teste · mensagens seguras em etapa futura' : 'Amigos · mensagens seguras em etapa futura'),
          trailing: const Icon(Icons.chevron_right),
          onTap: () => Navigator.of(context).push(MaterialPageRoute<void>(builder: (_) => ChatThreadPage(api: widget.api, threadId: chat['thread_id'].toString(), title: other['display_name']?.toString() ?? other['username']?.toString() ?? 'Conversa', kind: chat['kind']?.toString() ?? 'friend'))),
        ));
      }),
    ],
  ]);
}

class ChatThreadPage extends StatelessWidget {
  const ChatThreadPage({super.key, required this.api, required this.threadId, required this.title, required this.kind});
  final ApiClient api;
  final String threadId;
  final String title;
  final String kind;
  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: Text(title)),
    body: Center(child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 560), child: Padding(padding: const EdgeInsets.all(24), child: Card(color: _panel, child: Padding(padding: const EdgeInsets.all(24), child: Column(mainAxisSize: MainAxisSize.min, children: [
      Icon(kind == 'trial' ? Icons.sports_soccer : Icons.lock_outline, color: _green, size: 42),
      const SizedBox(height: 14),
      Text(kind == 'trial' ? 'Sala de teste criada' : 'Conversa de amigos', style: Theme.of(context).textTheme.titleLarge),
      const SizedBox(height: 10),
      const Text('A sala está criada para as duas contas. O envio de mensagens ficará desativado até a implementação do chat P2P/E2E, para não guardar conversas em texto aberto no servidor.', textAlign: TextAlign.center, style: TextStyle(color: Colors.grey, height: 1.5)),
      const SizedBox(height: 12),
      Text('ID da sala · ${threadId.substring(0, threadId.length < 8 ? threadId.length : 8)}', style: const TextStyle(color: Colors.grey, fontSize: 10)),
    ])))))),
  );
}

class TeamRosterPage extends StatefulWidget {
  const TeamRosterPage({super.key, required this.api});
  final ApiClient api;
  @override
  State<TeamRosterPage> createState() => _TeamRosterPageState();
}

class _TeamRosterPageState extends State<TeamRosterPage> {
  Map<String, dynamic> _profile = {};
  List<Map<String, dynamic>> _requests = [];
  bool _busy = true;
  String? _error;
  @override
  void initState() { super.initState(); _load(); }

  Future<void> _load() async {
    setState(() { _busy = true; _error = null; });
    try {
      final data = await widget.api.send('GET', '/me/profile');
      _profile = data['profile'] as Map<String, dynamic>? ?? {};
      final results = await Future.wait([
        widget.api.send('GET', '/profiles/${_profile['user_id']}'),
        widget.api.send('GET', '/teams/join-requests'),
      ]);
      _profile = results[0]['profile'] as Map<String, dynamic>? ?? _profile;
      _requests = (results[1]['requests'] as List<dynamic>? ?? []).whereType<Map<String, dynamic>>().toList();
    } catch (e) { _error = e.toString(); }
    if (mounted) setState(() => _busy = false);
  }

  Future<void> _respond(String id, String decision) async {
    try {
      await widget.api.send('POST', '/teams/join-requests/$id/respond', body: {'decision': decision});
      await _load();
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(decision == 'trial' ? 'Sala criada; aparece em Amigos → Conversas.' : decision == 'accept' ? 'Jogador adicionado ao elenco.' : 'Pedido recusado.')));
    } catch (e) { if (mounted) setState(() => _error = e.toString()); }
  }

  @override
  Widget build(BuildContext context) {
    final roster = (_profile['roster'] as List<dynamic>? ?? []).whereType<Map<String, dynamic>>().toList();
    final requests = _requests;
    final limit = (_profile['roster_limit'] as num?)?.toInt() ?? 8;
    return ListView(padding: const EdgeInsets.all(26), children: [
      Text('Elenco do time', style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w900)),
      Text('${_profile['team_name'] ?? 'Meu time'} · ${roster.length}/$limit jogadores', style: TextStyle(color: Colors.grey.shade400)),
      if (_error != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, style: const TextStyle(color: Colors.orangeAccent))),
      if (_busy) const Padding(padding: EdgeInsets.all(18), child: Center(child: CircularProgressIndicator())),
      const SizedBox(height: 18),
      Text('PEDIDOS PARA ENTRAR', style: TextStyle(color: Colors.grey.shade400, fontSize: 10, fontWeight: FontWeight.bold, letterSpacing: 1.5)),
      if (!_busy && requests.isEmpty) const Padding(padding: EdgeInsets.only(top: 10), child: InfoBanner(text: 'Nenhum pedido pendente. Quando um jogador pedir entrada, ele aparecerá aqui e em Avisos.')),
      ...requests.map((request) {
        final player = request['player'] as Map<String, dynamic>? ?? {};
        final id = request['request_id']?.toString() ?? '';
        return Card(color: _panel, child: Padding(padding: const EdgeInsets.all(14), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          ListTile(contentPadding: EdgeInsets.zero, leading: RemoteAvatar(api: widget.api, url: player['avatar_url']?.toString() ?? '', fallback: Icons.person_outline, radius: 23), title: Text(player['display_name']?.toString() ?? player['username']?.toString() ?? 'Jogador'), subtitle: Text('${player['position'] ?? 'Posição pendente'} · ${player['platform'] ?? ''}')),
          Wrap(spacing: 8, runSpacing: 8, children: [
            FilledButton.icon(onPressed: () => _respond(id, 'accept'), icon: const Icon(Icons.check, size: 16), label: const Text('Aceitar direto')),
            OutlinedButton.icon(onPressed: () => _respond(id, 'trial'), icon: const Icon(Icons.chat_outlined, size: 16), label: const Text('Fazer teste')),
            TextButton.icon(onPressed: () => _respond(id, 'decline'), icon: const Icon(Icons.close, size: 16), label: const Text('Recusar')),
          ]),
        ])));
      }),
      const SizedBox(height: 18),
      Text('JOGADORES NO ELENCO', style: TextStyle(color: Colors.grey.shade400, fontSize: 10, fontWeight: FontWeight.bold, letterSpacing: 1.5)),
      if (!_busy && roster.isEmpty) const Padding(padding: EdgeInsets.only(top: 10), child: InfoBanner(text: 'Seu elenco ainda está vazio.')),
      ...roster.map((player) => Card(color: _panel, child: ListTile(leading: RemoteAvatar(api: widget.api, url: player['avatar_url']?.toString() ?? '', fallback: Icons.person_outline, radius: 22), title: Text(player['display_name']?.toString() ?? player['username']?.toString() ?? 'Jogador'), subtitle: Text('${player['position'] ?? ''} · ${player['platform'] ?? ''}')))),
    ]);
  }
}

class TransferPage extends StatefulWidget {
  const TransferPage({super.key, required this.api});
  final ApiClient api;
  @override
  State<TransferPage> createState() => _TransferPageState();
}

class _TransferPageState extends State<TransferPage> {
  final _query = TextEditingController();
  String _membershipType = 'ofc';
  List<Map<String, dynamic>> _players = [];
  List<Map<String, dynamic>> _sent = [];
  bool _loading = false;
  String? _error;
  String? _notice;

  @override
  void initState() { super.initState(); _loadSent(); }
  @override
  void dispose() { _query.dispose(); super.dispose(); }

  Future<void> _search() async {
    final query = _query.text.trim();
    if (query.length < 2) { setState(() { _error = 'Digite pelo menos 2 caracteres para pesquisar.'; _players = []; }); return; }
    setState(() { _loading = true; _error = null; _notice = null; });
    try {
      final data = await widget.api.send('GET', '/transfers/players?q=${Uri.encodeQueryComponent(query)}');
      _players = (data['players'] as List<dynamic>? ?? []).whereType<Map<String, dynamic>>().toList();
    } catch (e) { _error = e.toString(); }
    if (mounted) setState(() => _loading = false);
  }

  Future<void> _loadSent() async {
    try {
      final data = await widget.api.send('GET', '/transfers/requests');
      _sent = (data['requests'] as List<dynamic>? ?? []).whereType<Map<String, dynamic>>().toList();
      if (mounted) setState(() {});
    } catch (_) {}
  }

  Future<void> _invite(Map<String, dynamic> player) async {
    setState(() { _error = null; _notice = null; });
    try {
      final result = await widget.api.send('POST', '/transfers/requests', body: {
        'player_id': player['user_id'], 'membership_type': _membershipType,
      });
      _notice = result['delivery'] == 'immediate'
          ? 'Convite enviado: o jogador está online e receberá o aviso agora.'
          : 'Convite enviado e guardado. O aviso chega quando o jogador abrir o app.';
      _players.removeWhere((item) => item['user_id'] == player['user_id']);
      await _loadSent();
    } catch (e) { _error = e.toString(); }
    if (mounted) setState(() {});
  }

  @override
  Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(26), children: [
    Container(padding: const EdgeInsets.all(22), decoration: BoxDecoration(gradient: const LinearGradient(colors: [Color(0xFF1B2B1D), Color(0xFF0D1A14)]), border: Border.all(color: const Color(0x4455A63A)), borderRadius: BorderRadius.circular(18)), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const Text('MERCADO DE JOGADORES', style: TextStyle(color: _green, fontSize: 10, fontWeight: FontWeight.bold, letterSpacing: 1.7)),
      const SizedBox(height: 8),
      Text('Encontre seu próximo reforço.', style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w900)),
      const SizedBox(height: 6),
      Text('Pesquise pelo nick do site ou Roblox. O convite vai para Avisos; se o jogador estiver offline, fica na fila até ele entrar.', style: TextStyle(color: Colors.grey.shade300, height: 1.5)),
    ])),
    const SizedBox(height: 18),
    Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Expanded(child: TextField(controller: _query, onSubmitted: (_) => _search(), decoration: const InputDecoration(labelText: 'Pesquisar jogador', hintText: 'Nick do jogador ou Roblox', prefixIcon: Icon(Icons.search)))),
      const SizedBox(width: 10),
      SizedBox(width: 150, child: DropdownButtonFormField<String>(value: _membershipType, decoration: const InputDecoration(labelText: 'Vínculo'), items: const [DropdownMenuItem(value: 'ofc', child: Text('OFC')), DropdownMenuItem(value: 'multi', child: Text('Multi'))], onChanged: (value) => setState(() => _membershipType = value ?? 'ofc'))),
      const SizedBox(width: 10),
      Padding(padding: const EdgeInsets.only(top: 8), child: FilledButton.icon(onPressed: _loading ? null : _search, icon: const Icon(Icons.search), label: const Text('Buscar'))),
    ]),
    if (_notice != null) Padding(padding: const EdgeInsets.only(top: 12), child: InfoBanner(text: _notice!)),
    if (_error != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, style: const TextStyle(color: Colors.orangeAccent))),
    const SizedBox(height: 16),
    Text('JOGADORES ENCONTRADOS', style: TextStyle(color: Colors.grey.shade400, fontSize: 10, fontWeight: FontWeight.bold, letterSpacing: 1.5)),
    const SizedBox(height: 8),
    if (_loading) const Center(child: Padding(padding: EdgeInsets.all(18), child: CircularProgressIndicator())),
    if (!_loading && _query.text.trim().length >= 2 && _players.isEmpty && _error == null) const InfoBanner(text: 'Nenhum jogador encontrado com esse nome.'),
    ..._players.map((player) {
      final online = player['online'] == true;
      return Card(color: _panel, child: Padding(padding: const EdgeInsets.all(14), child: Row(children: [
        CircleAvatar(backgroundColor: const Color(0xFF233522), child: Icon(Icons.person_outline, color: _green)),
        const SizedBox(width: 12),
        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(player['display_name']?.toString() ?? player['username']?.toString() ?? 'Jogador', style: const TextStyle(fontWeight: FontWeight.bold)),
          const SizedBox(height: 3),
          Text('@${player['game_username'] ?? '—'} · ${player['position'] ?? 'posição não definida'} · ${player['platform'] ?? 'plataforma não definida'}', style: TextStyle(color: Colors.grey.shade400, fontSize: 11)),
          const SizedBox(height: 5),
          Text(online ? '● Online agora' : '○ Offline · convite fica salvo em Avisos', style: TextStyle(color: online ? _green : Colors.grey.shade500, fontSize: 10)),
        ])),
        const SizedBox(width: 12),
        FilledButton.icon(onPressed: () => _invite(player), icon: const Icon(Icons.person_add_alt_1, size: 17), label: const Text('Convidar')),
      ])));
    }),
    const SizedBox(height: 22),
    const Divider(color: Color(0xFF293329)),
    const SizedBox(height: 8),
    Text('CONVITES ENVIADOS', style: TextStyle(color: Colors.grey.shade400, fontSize: 10, fontWeight: FontWeight.bold, letterSpacing: 1.5)),
    const SizedBox(height: 8),
    if (_sent.isEmpty) Text('Os pedidos que seu time enviou aparecerão aqui.', style: TextStyle(color: Colors.grey.shade500)),
    ..._sent.take(15).map((row) {
      final player = row['player'] as Map<String, dynamic>? ?? {};
      return ListTile(leading: const Icon(Icons.outgoing_mail, color: _green), title: Text(player['display_name']?.toString() ?? player['username']?.toString() ?? 'Jogador'), subtitle: Text('${row['membership_type'] == 'ofc' ? 'OFC' : 'Multi'} · ${row['status']}'), trailing: Text((row['status']?.toString() ?? '').toUpperCase(), style: const TextStyle(color: _green, fontSize: 10, fontWeight: FontWeight.bold)));
    }),
  ]);
}

class NotificationsPage extends StatefulWidget {
  const NotificationsPage({super.key, required this.api, required this.role, required this.onChanged});
  final ApiClient api;
  final String role;
  final VoidCallback onChanged;
  @override
  State<NotificationsPage> createState() => _NotificationsPageState();
}

class _NotificationsPageState extends State<NotificationsPage> {
  List<Map<String, dynamic>> _notifications = [];
  bool _loading = true;
  String? _error;
  Timer? _timer;

  @override
  void initState() { super.initState(); _load(); _timer = Timer.periodic(const Duration(seconds: 15), (_) => _load()); }
  @override
  void dispose() { _timer?.cancel(); super.dispose(); }

  Future<void> _load() async {
    try {
      final data = await widget.api.send('GET', '/notifications');
      _notifications = (data['notifications'] as List<dynamic>? ?? []).whereType<Map<String, dynamic>>().toList();
      _error = null;
    } catch (e) { _error = e.toString(); }
    if (mounted) setState(() => _loading = false);
  }

  Future<void> _respond(Map<String, dynamic> item, String decision) async {
    try {
      await widget.api.send('POST', '/transfers/requests/${item['transfer_request_id']}/respond', body: {'decision': decision});
      await widget.api.send('POST', '/notifications/${item['id']}/read');
      await _load();
      widget.onChanged();
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(decision == 'accept' ? 'Convite aceito. O time entrou na sua lista de vínculos.' : 'Convite recusado.')));
    } catch (e) { if (mounted) setState(() => _error = e.toString()); }
  }

  Future<void> _respondFriend(Map<String, dynamic> item, bool accept) async {
    try {
      final requestId = item['friend_request_id']?.toString();
      if (requestId == null || requestId.isEmpty) throw const ApiException('Pedido de amizade inválido.');
      await widget.api.send('POST', '/friends/requests/$requestId/${accept ? 'accept' : 'decline'}');
      await widget.api.send('POST', '/notifications/${item['id']}/read');
      await _load();
      widget.onChanged();
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(accept ? 'Pedido aceito. A pessoa já está na seção Amigos.' : 'Pedido recusado.')));
    } catch (e) { if (mounted) setState(() => _error = e.toString()); }
  }

  Future<void> _respondTeamJoin(Map<String, dynamic> item, String decision) async {
    try {
      await widget.api.send('POST', '/teams/join-requests/${item['team_join_request_id']}/respond', body: {'decision': decision});
      await widget.api.send('POST', '/notifications/${item['id']}/read');
      await _load();
      widget.onChanged();
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(decision == 'trial' ? 'Convite para teste enviado. A sala apareceu em Amigos → Conversas.' : decision == 'accept' ? 'Jogador adicionado ao elenco.' : 'Pedido recusado.')));
    } catch (e) { if (mounted) setState(() => _error = e.toString()); }
  }

  Future<void> _respondGame(Map<String, dynamic> item, bool accept) async {
    try {
      await widget.api.send('POST', '/game-invites/${item['game_invite_id']}/respond', body: {'decision': accept ? 'accept' : 'decline'});
      await widget.api.send('POST', '/notifications/${item['id']}/read');
      await _load();
      widget.onChanged();
      if (mounted) ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(accept ? 'Convite aceito; combine a partida na conversa.' : 'Convite recusado.')));
    } catch (e) { if (mounted) setState(() => _error = e.toString()); }
  }

  Future<void> _markRead(Map<String, dynamic> item) async {
    try { await widget.api.send('POST', '/notifications/${item['id']}/read'); await _load(); widget.onChanged(); } catch (_) {}
  }

  @override
  Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(26), children: [
    Text('Avisos', style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w900)),
    const SizedBox(height: 6),
    Text('Pedidos entregues na hora quando você está online; os que chegam enquanto está offline ficam guardados aqui para a próxima vez que abrir o app.', style: TextStyle(color: Colors.grey.shade400, height: 1.5)),
    if (_error != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, style: const TextStyle(color: Colors.orangeAccent))),
    if (_loading) const Padding(padding: EdgeInsets.all(20), child: Center(child: CircularProgressIndicator())),
    if (!_loading && _notifications.isEmpty) const Padding(padding: EdgeInsets.only(top: 22), child: InfoBanner(text: 'Você ainda não tem avisos.')),
    ..._notifications.map((item) {
      final isInvite = item['kind'] == 'transfer_invite';
      final isFriendRequest = item['kind'] == 'friend_request';
      final isTeamJoin = item['kind'] == 'team_join_request';
      final isGameInvite = item['kind'] == 'game_invite';
      final canRespond = ((isInvite && widget.role == 'player') || isFriendRequest || (isTeamJoin && widget.role == 'team') || isGameInvite) && item['read'] != true;
      return Card(color: _panel, shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14), side: BorderSide(color: item['read'] == true ? const Color(0xFF293329) : _green.withOpacity(.42))), child: Padding(padding: const EdgeInsets.all(16), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [Icon(isInvite ? Icons.move_to_inbox_outlined : isFriendRequest ? Icons.person_add_alt_1 : isTeamJoin ? Icons.group_add_outlined : isGameInvite ? Icons.sports_soccer : Icons.notifications_active_outlined, color: _green, size: 19), const SizedBox(width: 9), Expanded(child: Text(item['title']?.toString() ?? 'Aviso', style: const TextStyle(fontWeight: FontWeight.bold))), if (item['read'] != true) const Chip(label: Text('NOVO', style: TextStyle(fontSize: 9)), visualDensity: VisualDensity.compact, backgroundColor: Color(0xFF24351F))]),
        const SizedBox(height: 6),
        Text(item['body']?.toString() ?? '', style: TextStyle(color: Colors.grey.shade300, height: 1.45)),
        const SizedBox(height: 8),
        Text(item['delivered_at'] == null ? 'Guardado para entregar quando você voltar online' : 'Entregue · ${item['created_at'] ?? ''}', style: TextStyle(color: Colors.grey.shade500, fontSize: 10)),
        if (canRespond) ...[
          const SizedBox(height: 12),
          if (isTeamJoin) Wrap(spacing: 8, runSpacing: 8, children: [
            FilledButton.icon(onPressed: () => _respondTeamJoin(item, 'accept'), icon: const Icon(Icons.check, size: 17), label: const Text('Aceitar direto')),
            OutlinedButton.icon(onPressed: () => _respondTeamJoin(item, 'trial'), icon: const Icon(Icons.chat_bubble_outline, size: 17), label: const Text('Fazer teste')),
            OutlinedButton.icon(onPressed: () => _respondTeamJoin(item, 'decline'), icon: const Icon(Icons.close, size: 17), label: const Text('Recusar')),
          ]) else if (isGameInvite) Wrap(spacing: 9, children: [
            FilledButton.icon(onPressed: () => _respondGame(item, true), icon: const Icon(Icons.check, size: 17), label: const Text('Aceitar convite')),
            OutlinedButton.icon(onPressed: () => _respondGame(item, false), icon: const Icon(Icons.close, size: 17), label: const Text('Recusar')),
          ]) else Wrap(spacing: 9, children: [
            FilledButton.icon(onPressed: () => isFriendRequest ? _respondFriend(item, true) : _respond(item, 'accept'), icon: const Icon(Icons.check, size: 17), label: Text(isFriendRequest ? 'Aceitar pessoa' : 'Aceitar filiação')),
            OutlinedButton.icon(onPressed: () => isFriendRequest ? _respondFriend(item, false) : _respond(item, 'decline'), icon: const Icon(Icons.close, size: 17), label: const Text('Recusar')),
          ]),
        ] else if (item['read'] != true) Align(alignment: Alignment.centerRight, child: TextButton(onPressed: () => _markRead(item), child: const Text('Marcar como lido'))),
      ])));
    }),
  ]);
}

class TournamentsPage extends StatefulWidget {
  const TournamentsPage({super.key, required this.api, required this.role});
  final ApiClient api;
  final String role;
  @override
  State<TournamentsPage> createState() => _TournamentsPageState();
}

class _TournamentsPageState extends State<TournamentsPage> {
  List<Map<String, dynamic>> _items = [];
  bool _busy = true;
  String? _error;
  @override
  void initState() { super.initState(); _load(); }
  Future<void> _load() async {
    setState(() { _busy = true; _error = null; });
    try {
      final result = await widget.api.send('GET', '/tournaments');
      _items = (result['tournaments'] as List<dynamic>? ?? []).whereType<Map<String, dynamic>>().toList();
    } catch (e) { _error = e.toString(); }
    if (mounted) setState(() => _busy = false);
  }
  Future<void> _join(String id) async {
    try { await widget.api.send('POST', '/tournaments/$id/join'); await _load(); if (mounted) ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Inscrição enviada.'))); }
    catch (e) { if (mounted) setState(() => _error = e.toString()); }
  }
  @override
  Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(26), children: [
    Text('Campeonatos Oficiais', style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w900)),
    Text(widget.role == 'player' ? 'Campeonatos X1 disponíveis para jogadores.' : 'Campeonatos de times disponíveis para clubes.', style: TextStyle(color: Colors.grey.shade400)),
    if (_error != null) Padding(padding: const EdgeInsets.only(top: 12), child: Text(_error!, style: const TextStyle(color: Colors.orangeAccent))),
    if (_busy) const Padding(padding: EdgeInsets.all(18), child: Center(child: CircularProgressIndicator())),
    if (!_busy && _items.isEmpty) const Padding(padding: EdgeInsets.only(top: 16), child: InfoBanner(text: 'Ainda não há campeonatos oficiais abertos para sua categoria.')),
    ..._items.map((item) => Card(color: _panel, child: Padding(padding: const EdgeInsets.all(18), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Row(children: [const Icon(Icons.emoji_events_outlined, color: _green), const SizedBox(width: 10), Expanded(child: Text(item['name']?.toString() ?? 'Campeonato', style: const TextStyle(fontWeight: FontWeight.bold, fontSize: 18)))]),
      const SizedBox(height: 8),
      Text('${item['mode'] == 'x1' ? 'X1' : 'Times'} · ${item['has_groups'] == true ? '${item['group_count']} grupos' : 'sem fase de grupos'} · ${item['entry_count'] ?? 0} inscrições', style: TextStyle(color: Colors.grey.shade400)),
      const SizedBox(height: 12),
      FilledButton.icon(onPressed: item['eligible'] == true ? () => _join(item['tournament_id'].toString()) : null, icon: const Icon(Icons.how_to_reg), label: Text(item['eligible'] == true ? 'Inscrever-se' : 'Fora da lista permitida')),
    ])))),
  ]);
}

class AdminPage extends StatefulWidget {
  const AdminPage({super.key, required this.api, required this.owner});
  final ApiClient api;
  final bool owner;
  @override
  State<AdminPage> createState() => _AdminPageState();
}

class _AdminPageState extends State<AdminPage> {
  final _adminName = TextEditingController();
  final _tournamentName = TextEditingController();
  final _allowedNames = TextEditingController();
  final _groupCount = TextEditingController(text: '4');
  List<Map<String, dynamic>> _reports = [];
  List<Map<String, dynamic>> _admins = [];
  String _mode = 'x1';
  String _eligibility = 'all';
  String _banDays = '7';
  bool _groups = false;
  bool _busy = true;
  String? _error;
  String? _notice;
  @override
  void initState() { super.initState(); _load(); }
  @override
  void dispose() { _adminName.dispose(); _tournamentName.dispose(); _allowedNames.dispose(); _groupCount.dispose(); super.dispose(); }
  Future<void> _load() async {
    setState(() { _busy = true; _error = null; });
    try {
      final reports = await widget.api.send('GET', '/admin/reports');
      _reports = (reports['reports'] as List<dynamic>? ?? []).whereType<Map<String, dynamic>>().toList();
      if (widget.owner) {
        final admins = await widget.api.send('GET', '/admin/admins');
        _admins = (admins['admins'] as List<dynamic>? ?? []).whereType<Map<String, dynamic>>().toList();
      }
    } catch (e) { _error = e.toString(); }
    if (mounted) setState(() => _busy = false);
  }
  Future<void> _grantAdmin() async {
    try { await widget.api.send('POST', '/admin/admins', body: {'username': _adminName.text.trim()}); _adminName.clear(); _notice = 'Acesso administrativo concedido.'; await _load(); }
    catch (e) { _error = e.toString(); }
    if (mounted) setState(() {});
  }
  Future<void> _revokeAdmin(String id) async {
    try { await widget.api.send('DELETE', '/admin/admins/$id'); _notice = 'Acesso removido.'; await _load(); }
    catch (e) { _error = e.toString(); }
    if (mounted) setState(() {});
  }
  Future<void> _resolve(Map<String, dynamic> report, String decision) async {
    try {
      await widget.api.send('POST', '/admin/reports/${report['report_id']}/resolve', body: {'decision': decision, if (decision == 'ban') 'days': int.parse(_banDays)});
      _notice = decision == 'ban' ? 'Conta suspensa e denúncia revisada.' : 'Denúncia arquivada sem suspensão.';
      await _load();
    } catch (e) { _error = e.toString(); }
    if (mounted) setState(() {});
  }
  Future<void> _createTournament() async {
    final allowed = _allowedNames.text.split(RegExp(r'[,;]+')).where((e) => e.trim().isNotEmpty).map((e) => e.trim()).toList();
    try {
      await widget.api.send('POST', '/admin/tournaments', body: {
        'name': _tournamentName.text.trim(), 'mode': _mode, 'has_groups': _groups,
        if (_groups) 'group_count': int.tryParse(_groupCount.text) ?? 0,
        'eligibility': _eligibility, 'allowed_usernames': _eligibility == 'manual' ? allowed : <String>[],
      });
      _notice = 'Campeonato oficial criado.'; _tournamentName.clear(); _allowedNames.clear(); await _load();
    } catch (e) { _error = e.toString(); }
    if (mounted) setState(() {});
  }
  @override
  Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(26), children: [
    Text('Administração', style: Theme.of(context).textTheme.headlineMedium?.copyWith(fontWeight: FontWeight.w900)),
    const Text('Ações administrativas registradas no servidor. Administradores possuem o mesmo conjunto de ferramentas; apenas a conta proprietária promove ou remove administradores.'),
    if (_notice != null) Padding(padding: const EdgeInsets.only(top: 10), child: Text(_notice!, style: const TextStyle(color: _green))),
    if (_error != null) Padding(padding: const EdgeInsets.only(top: 10), child: Text(_error!, style: const TextStyle(color: Colors.orangeAccent))),
    if (_busy) const Padding(padding: EdgeInsets.all(18), child: Center(child: CircularProgressIndicator())),
    if (widget.owner) Card(color: _panel, child: ExpansionTile(title: const Text('Gerenciar administradores'), subtitle: const Text('Conceder ou retirar acesso de contas existentes'), children: [
      Padding(padding: const EdgeInsets.all(16), child: Row(children: [Expanded(child: TextField(controller: _adminName, decoration: const InputDecoration(labelText: 'Nome de usuário no app'))), const SizedBox(width: 8), FilledButton(onPressed: _grantAdmin, child: const Text('Promover'))])),
      ..._admins.map((admin) => ListTile(title: Text(admin['username']?.toString() ?? ''), trailing: IconButton(tooltip: 'Remover administrador', onPressed: () => _revokeAdmin(admin['user_id'].toString()), icon: const Icon(Icons.remove_circle_outline, color: Colors.redAccent)))),
    ])),
    Card(color: _panel, child: ExpansionTile(title: const Text('Criar campeonato oficial'), subtitle: const Text('X1 ou times · fase de grupos opcional · elegibilidade geral ou lista manual'), children: [
      Padding(padding: const EdgeInsets.all(16), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        TextField(controller: _tournamentName, maxLength: 80, decoration: const InputDecoration(labelText: 'Nome do campeonato')),
        const SizedBox(height: 10),
        DropdownButtonFormField<String>(value: _mode, decoration: const InputDecoration(labelText: 'Formato'), items: const [DropdownMenuItem(value: 'x1', child: Text('X1 · jogadores')), DropdownMenuItem(value: 'teams', child: Text('Times · clubes'))], onChanged: (v) => setState(() => _mode = v ?? 'x1')),
        SwitchListTile(value: _groups, title: const Text('Ter fase de grupos'), onChanged: (v) => setState(() => _groups = v)),
        if (_groups) TextField(controller: _groupCount, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Quantidade de grupos (2–32)')),
        DropdownButtonFormField<String>(value: _eligibility, decoration: const InputDecoration(labelText: 'Quem pode participar?'), items: const [DropdownMenuItem(value: 'all', child: Text('Todos da categoria')), DropdownMenuItem(value: 'manual', child: Text('Lista de contas escolhidas'))], onChanged: (v) => setState(() => _eligibility = v ?? 'all')),
        if (_eligibility == 'manual') TextField(controller: _allowedNames, maxLines: 2, decoration: const InputDecoration(labelText: 'Usuários permitidos, separados por vírgula', helperText: 'X1: contas de jogador · Times: contas de clube')),
        const SizedBox(height: 10),
        FilledButton.icon(onPressed: _createTournament, icon: const Icon(Icons.add), label: const Text('Criar campeonato')),
      ])),
    ])),
    Card(color: _panel, child: ExpansionTile(title: Text('Denúncias pendentes · ${_reports.length}'), subtitle: const Text('Confira as evidências antes de tomar qualquer medida'), children: [
      if (_reports.isEmpty) const Padding(padding: EdgeInsets.all(14), child: Text('Nenhuma denúncia aguardando revisão.')),
      ..._reports.map((report) => Padding(padding: const EdgeInsets.all(14), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('${report['target_username']} · ${report['category']}', style: const TextStyle(fontWeight: FontWeight.bold)),
        Text('Enviada por ${report['reporter']} · ${report['created_at']}'),
        const SizedBox(height: 6), Text(report['reason']?.toString() ?? ''),
        Row(children: [const Text('Banimento: '), DropdownButton<String>(value: _banDays, items: const [DropdownMenuItem(value: '1', child: Text('1 dia')), DropdownMenuItem(value: '3', child: Text('3 dias')), DropdownMenuItem(value: '7', child: Text('7 dias')), DropdownMenuItem(value: '30', child: Text('30 dias'))], onChanged: (v) => setState(() => _banDays = v ?? '7'))]),
        Wrap(spacing: 8, children: [FilledButton(onPressed: () => _resolve(report, 'ban'), child: const Text('Confirmar e banir')), OutlinedButton(onPressed: () => _resolve(report, 'dismiss'), child: const Text('Arquivar'))]),
        const Divider(height: 24),
      ]))),
    ])),
  ]);
}

class AboutPage extends StatelessWidget {
  const AboutPage({super.key});
  @override
  Widget build(BuildContext context) => ListView(padding: const EdgeInsets.all(28), children: [
    Container(
      padding: const EdgeInsets.all(26),
      decoration: BoxDecoration(gradient: const LinearGradient(colors: [Color(0xFF1B2B1D), Color(0xFF0D1A14)], begin: Alignment.topLeft, end: Alignment.bottomRight), border: Border.all(color: const Color(0x4455A63A)), borderRadius: BorderRadius.circular(20)),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const Row(children: [Icon(Icons.info_outline, color: _green, size: 18), SizedBox(width: 8), Text('GUIA DA COMUNIDADE', style: TextStyle(color: _green, fontSize: 10, fontWeight: FontWeight.bold, letterSpacing: 2))]),
        const SizedBox(height: 14),
        Text('SOBRE O RSS', style: Theme.of(context).textTheme.headlineLarge?.copyWith(fontWeight: FontWeight.w900, letterSpacing: -1)),
        const SizedBox(height: 9),
        Text('Mais que uma partida: uma comunidade que organiza práticas, campeonatos, rankings e equipes.', style: TextStyle(color: Colors.grey.shade300, height: 1.5)),
      ]),
    ),
    const SizedBox(height: 18),
    const _AboutSection(index: '01', label: 'PRÁTICA DA COMUNIDADE', title: 'Amis', facts: ['3v3 ou 4v4', 'Servidor privado', '20 minutos', '2 tempos de 10 min', '1 pausa por tempo'], paragraphs: [
      'Os famosos amis são amistosos: práticas internas criadas pelos próprios jogadores da comunidade.',
      'O amis é o jogo organizado pela própria comunidade, longe das partidas oficiais. É o compromisso dos jogadores para treinar juntos, testar encaixes e manter o nível das equipes em dia.',
      'A partida é disputada em estilo 3v3 ou 4v4 e acontece em servidores privados, o que garante controle total sobre as regras e sobre quem entra em quadra.',
      'Os admins do servidor configuram 20 minutos de jogo, divididos em dois tempos de 10 minutos. Cada tempo dá direito a uma pausa, que pode ser usada para trocar os jogadores.',
      'A pausa também pode ser pedida com a bola rolando, desde que nenhum dos dois times esteja em ataque. Assim o jogo não é interrompido no meio de uma jogada de perigo.',
      'No fim, o amis é isso: organização simples, regra clara e jogo competitivo. Configure o servidor, avise os times e deixe a quadra decidir.',
    ]),
    const _AboutSection(index: '02', label: 'COMPETIÇÃO ORGANIZADA', title: 'Campeonatos', facts: ['Organização comunitária', 'Partidas privadas', 'Regras por edição', 'DC e TTK'], paragraphs: [
      'Os campeonatos de RSS são organizados pela comunidade, como os amis, mas cada competição apresenta regras adicionais e um regulamento próprio.',
      'Os campeonatos de Realistic Street Soccer (RSS) nascem na própria comunidade e acontecem em servidores privados, como os amis. A diferença é que cada competição define regras adicionais sobre inscrições, elencos, partidas e conduta.',
      'Um exemplo é a SCC, campeonato que está em sua sétima temporada, a S7, e reúne oito equipes competitivas e organizadas. Seus confrontos seguem regras específicas, que podem ser diferentes das usadas em amis e em outras competições.',
      'Existem campeonatos de DC, organizados no Discord, e de TTK, ligados ao TikTok. As competições de DC são as mais consolidadas na comunidade brasileira.',
      'Como não existe um único regulamento para todos os torneios, é importante conferir as regras da edição antes de entrar em uma partida. O que vale em um campeonato pode não valer em outro.',
      'Em resumo, o campeonato transforma o amis em uma competição com temporada, organização e regras próprias. Para participar sem problemas, conheça o regulamento e acompanhe os canais oficiais de cada torneio.',
    ]),
    const _AboutSection(index: '03', label: 'RANKING DA COMUNIDADE', title: 'Top BR', facts: ['Opinativo', 'Não oficial', 'Times e jogadores', 'Mobile · Console · PC'], paragraphs: [
      'O Top BR é uma classificação opinativa feita, em geral, por “fifas” ou por jogadores da comunidade — não uma tabela oficial do jogo.',
      'Por ser baseado na opinião de quem o organiza, o Top BR não segue uma pontuação automática do Roblox nem um ranking oficial de Realistic Street Soccer. Cada lista reflete os critérios e a visão de seu autor.',
      'A classificação pode comparar equipes ou jogadores de mobile, console e PC. Há listas voltadas a times e outras separadas por plataforma, então é importante verificar exatamente o que está sendo ranqueado.',
      'O Top BR também é alvo frequente de críticas. Parte da comunidade discorda de algumas posições, aponta erros de análise ou questiona a visão de quem montou a lista.',
      'Quando alguém chama o autor de “fifa random”, está questionando sua credibilidade. Nesse uso informal, “random” se refere a uma pessoa nova na comunidade ou considerada pouco habilidosa. A expressão faz parte do debate, mas não comprova, sozinha, que a lista esteja errada.',
      'O melhor jeito de acompanhar um Top BR é tratá-lo como uma opinião do cenário: observe os critérios, compare com outras listas e participe do debate com respeito.',
    ]),
    const _AboutSection(index: '04', label: 'TIMES E MERCADO', title: 'Equipes', facts: ['Amigos ou recrutamento', 'Jogadores livres', 'Até 3 equipes OFC', 'Amis e campeonatos'], paragraphs: [
      'As equipes de RSS funcionam como times do futebol da vida real: nascem de grupos de amigos ou do recrutamento de jogadores livres no mercado.',
      'Uma equipe pode começar com amigos que já jogam juntos ou com uma pessoa disposta a montar um elenco. Nesse segundo caso, o organizador procura jogadores livres no mercado e forma o time por meio de recrutamento.',
      'Depois de formada, a equipe pode treinar, disputar amis e participar de campeonatos. O mercado funciona como ponto de encontro entre times que precisam de reforços e jogadores que procuram uma nova equipe.',
      'Assim como no futebol real, cada time constrói sua identidade e sua organização. No RSS, porém, um jogador pode escolher até três equipes como vínculos OFC; equipes adicionais ficam como Multi.',
      'Esse vínculo OFC/Multi não vale automaticamente em todas as competições. Alguns campeonatos permitem que o jogador seja inscrito por apenas uma equipe; por isso, é necessário consultar o regulamento antes de confirmar a participação.',
      'No fim, formar uma equipe é como montar um time de futebol: é preciso reunir jogadores, organizar a rotina e respeitar as regras de cada competição. No mercado, sempre há espaço para quem procura um time e para quem busca um reforço.',
    ]),
    const Padding(padding: EdgeInsets.symmetric(vertical: 14), child: Text('Projeto independente, feito pela comunidade; não é oficial nem afiliado à Roblox.', style: TextStyle(color: Color(0xFF839080), fontSize: 11))),
  ]);
}

class _AboutSection extends StatelessWidget {
  const _AboutSection({required this.index, required this.label, required this.title, required this.paragraphs, required this.facts});
  final String index, label, title;
  final List<String> paragraphs, facts;
  @override
  Widget build(BuildContext context) => Card(
    color: _panel,
    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18), side: const BorderSide(color: Color(0xFF29392B))),
    child: Padding(padding: const EdgeInsets.all(22), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text(label, style: const TextStyle(color: _green, fontSize: 9, fontWeight: FontWeight.bold, letterSpacing: 1.6)), const SizedBox(height: 5), Text(title, style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w900))])),
        Text(index, style: TextStyle(color: _green.withOpacity(.45), fontSize: 24, fontWeight: FontWeight.w900)),
      ]),
      const SizedBox(height: 12),
      Wrap(spacing: 7, runSpacing: 7, children: facts.map((fact) => Chip(label: Text(fact), visualDensity: VisualDensity.compact, backgroundColor: const Color(0xFF18251A), side: BorderSide(color: _green.withOpacity(.22)))).toList()),
      const SizedBox(height: 10),
      ...paragraphs.map((paragraph) => Padding(padding: const EdgeInsets.only(top: 9), child: Text(paragraph, style: TextStyle(color: Colors.grey.shade300, height: 1.55, fontSize: 12)))),
    ])),
  );
}

class ChatPlaceholderPage extends StatelessWidget {
  const ChatPlaceholderPage({super.key});
  @override
  Widget build(BuildContext context) => Center(child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 520), child: const Padding(padding: EdgeInsets.all(28), child: InfoBanner(text: 'O cliente de chat P2P ainda está sendo construído. Esta tela não envia mensagens. Primeiro vamos conectar login e perfis; depois implementamos chaves no aparelho, WebRTC e a caixa offline cifrada.'))));
}

class InfoBanner extends StatelessWidget {
  const InfoBanner({super.key, required this.text});
  final String text;
  @override
  Widget build(BuildContext context) => Container(padding: const EdgeInsets.all(16), decoration: BoxDecoration(color: const Color(0x1AC9F36A), border: Border.all(color: const Color(0x55C9F36A)), borderRadius: BorderRadius.circular(12)), child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [const Icon(Icons.info_outline, color: _green), const SizedBox(width: 12), Expanded(child: Text(text, style: TextStyle(color: Colors.grey.shade200, height: 1.5)))]));
}
