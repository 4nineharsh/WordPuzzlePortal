from flask import Flask, render_template, request
from flask_socketio import SocketIO, join_room, leave_room, emit
import random
import string

app = Flask(__name__)
app.config['SECRET_KEY'] = 'wordsearch_secret_2024'
socketio = SocketIO(app, cors_allowed_origins="*")

# In-memory store
rooms = {}

WORD_LISTS = [
    ["PYTHON", "FLASK", "SOCKET", "PUZZLE", "SEARCH", "BOARD", "PLAYER", "SCORE", "FOUND", "WORD"],
    ["DRAGON", "CASTLE", "KNIGHT", "WIZARD", "BATTLE", "QUEST", "SWORD", "MAGIC", "TOWER", "REALM"],
    ["OCEAN", "ISLAND", "PIRATE", "COMPASS", "ANCHOR", "VOYAGE", "SAILOR", "STORM", "SHORE", "SHIP"],
]

def generate_room_code():
    return ''.join(random.choices(string.ascii_uppercase, k=6))

def generate_word_search(words, size=15):
    grid = [['.' for _ in range(size)] for _ in range(size)]
    placed_words = []
    directions = [(0,1),(1,0),(1,1),(0,-1),(-1,0),(-1,-1),(1,-1),(-1,1)]

    for word in words:
        placed = False
        for _ in range(200):
            direction = random.choice(directions)
            dr, dc = direction
            row = random.randint(0, size-1)
            col = random.randint(0, size-1)
            end_row = row + dr * (len(word)-1)
            end_col = col + dc * (len(word)-1)
            if not (0 <= end_row < size and 0 <= end_col < size):
                continue
            can_place = True
            for i, letter in enumerate(word):
                r, c = row + dr*i, col + dc*i
                if grid[r][c] != '.' and grid[r][c] != letter:
                    can_place = False
                    break
            if can_place:
                cells = []
                for i, letter in enumerate(word):
                    r, c = row + dr*i, col + dc*i
                    grid[r][c] = letter
                    cells.append([r, c])
                placed_words.append({'word': word, 'cells': cells})
                placed = True
                break
        if not placed:
            placed_words.append({'word': word, 'cells': []})

    letters = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'
    for r in range(size):
        for c in range(size):
            if grid[r][c] == '.':
                grid[r][c] = random.choice(letters)
    return grid, placed_words

@app.route("/")
def home():
    return render_template("index.html")

@app.route("/lobby")
def lobby():
    return render_template("lobby.html")

@app.route("/game/<room>")
def game(room):
    return render_template("game.html", room=room)

# --- Socket Events ---

@socketio.on('create_room')
def on_create_room(data):
    player_name = data.get('playerName', 'Unknown')
    code = generate_room_code()
    while code in rooms:
        code = generate_room_code()

    word_list = random.choice(WORD_LISTS)
    grid, placed = generate_word_search(word_list)

    rooms[code] = {
        'owner': request.sid,
        'owner_name': player_name,
        'players': [],
        'started': False,
        'grid': grid,
        'words': placed,
        'found_words': [],
        'scores': {},
        'current_turn_index': 0,
        'word_list': word_list
    }

    join_room(code)
    rooms[code]['players'].append({'sid': request.sid, 'name': player_name})
    rooms[code]['scores'][request.sid] = 0

    emit('room_created', {'roomCode': code})

@socketio.on('join_room_req')
def on_join_room(data):
    player_name = data.get('playerName', 'Unknown')
    code = data.get('roomCode', '').upper()

    if code not in rooms:
        emit('join_error', {'message': 'Room not found. Check the code and try again.'})
        return

    room = rooms[code]
    if room['started']:
        emit('join_error', {'message': 'This game has already started.'})
        return

    join_room(code)
    room['players'].append({'sid': request.sid, 'name': player_name})
    room['scores'][request.sid] = 0

    player_list = [p['name'] for p in room['players']]
    emit('join_success', {'roomCode': code})
    emit('room_joined', {
        'roomCode': code,
        'players': player_list,
        'ownerName': room['owner_name'],
        'isOwner': False
    })
    emit('player_update', {
        'players': player_list,
        'ownerName': room['owner_name']
    }, to=code)

@socketio.on('get_room_info')
def on_get_room_info(data):
    code = data.get('roomCode', '').upper()
    is_owner = data.get('isOwner', False)
    player_name = data.get('playerName', 'Unknown')

    if code not in rooms:
        emit('join_error', {'message': 'Room not found.'})
        return

    room = rooms[code]
    # Update SID for owner reconnect
    if is_owner:
        room['owner'] = request.sid

    player_list = [p['name'] for p in room['players']]
    emit('room_joined', {
        'roomCode': code,
        'players': player_list,
        'ownerName': room['owner_name'],
        'isOwner': is_owner
    })

@socketio.on('start_game')
def on_start_game(data):
    code = data.get('roomCode', '').upper()
    if code not in rooms:
        return
    room = rooms[code]
    if request.sid != room['owner']:
        return

    room['started'] = True
    current_player = room['players'][0]['name'] if room['players'] else 'Unknown'

    emit('game_started', {
        'grid': room['grid'],
        'words': [w['word'] for w in room['words']],
        'currentPlayer': current_player,
        'scores': {p['name']: 0 for p in room['players']}
    }, to=code)

@socketio.on('submit_word')
def on_submit_word(data):
    code = data.get('roomCode', '').upper()
    word = data.get('word', '').upper()
    cells = data.get('cells', [])
    player_name = data.get('playerName', '')

    if code not in rooms:
        return
    room = rooms[code]

    # Check it's this player's turn
    idx = room['current_turn_index'] % len(room['players'])
    current = room['players'][idx]
    if current['sid'] != request.sid:
        emit('not_your_turn', {})
        return

    # Validate word
    found = False
    for w in room['words']:
        if w['word'] == word and word not in room['found_words']:
            sorted_cells = sorted([sorted(c) for c in w['cells']])
            sorted_submitted = sorted([sorted(c) for c in cells])
            if sorted_cells == sorted_submitted:
                found = True
                break

    if found:
        room['found_words'].append(word)
        room['scores'][request.sid] = room['scores'].get(request.sid, 0) + len(word)
        scores_by_name = {}
        for p in room['players']:
            scores_by_name[p['name']] = room['scores'].get(p['sid'], 0)

        room['current_turn_index'] += 1
        next_idx = room['current_turn_index'] % len(room['players'])
        next_player = room['players'][next_idx]['name']

        emit('word_found', {
            'word': word,
            'cells': cells,
            'foundBy': player_name,
            'scores': scores_by_name,
            'nextPlayer': next_player,
            'foundWords': room['found_words']
        }, to=code)

        if len(room['found_words']) == len(room['words']):
            winner = max(scores_by_name, key=scores_by_name.get)
            emit('game_over', {'scores': scores_by_name, 'winner': winner}, to=code)
    else:
        room['current_turn_index'] += 1
        next_idx = room['current_turn_index'] % len(room['players'])
        next_player = room['players'][next_idx]['name']
        emit('word_invalid', {'nextPlayer': next_player}, to=code)

@socketio.on('disconnect')
def on_disconnect():
    for code, room in list(rooms.items()):
        room['players'] = [p for p in room['players'] if p['sid'] != request.sid]
        if not room['players']:
            del rooms[code]
        else:
            player_list = [p['name'] for p in room['players']]
            emit('player_update', {'players': player_list, 'ownerName': room['owner_name']}, to=code)

if __name__ == "__main__":
    import webbrowser
    from threading import Timer
    def open_browser():
        webbrowser.open("http://127.0.0.1:5000")
    Timer(1, open_browser).start()
    socketio.run(app, debug=True)