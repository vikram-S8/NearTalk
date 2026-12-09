
let token = "";
let myName = "";
let currentRoom = "";
let socket = null;
let typingTimer = null;
let mode = "create";

const $ = id => document.getElementById(id);

const API_BASE = window.location.origin;


// ========================================
// INITIALIZE IP ADDRESS
// ========================================

async function loadNetworkInfo() {
    try {
        const response = await fetch("/api/network");

        if (!response.ok) {
            throw new Error("IP detection failed");
        }

        const data = await response.json();

        if (!data.ips || data.ips.length === 0) {
            $("hostIps").textContent =
                "IP unavailable. Check your network connection.";
            return;
        }

        $("hostIps").innerHTML = "";

        data.ips.forEach(ip => {
            const link = document.createElement("div");
            const url = `http://${ip}:${data.port}`;

            link.textContent = url;
            link.title = "Click to copy";

            link.style.cursor = "pointer";

            link.onclick = async () => {
                await navigator.clipboard.writeText(url);
                link.textContent = "Copied: " + url;
            };

            $("hostIps").appendChild(link);
        });

    } catch (error) {
        $("hostIps").textContent =
            "Could not detect IP address.";
    }
}


// ========================================
// NAVIGATION
// ========================================

function showMode(selectedMode) {

    mode = selectedMode;

    $("homeScreen").hidden = selectedMode !== "home";
    $("formScreen").hidden =
        selectedMode !== "create" &&
        selectedMode !== "join";

    $("chatScreen").hidden = true;

    if (selectedMode === "home") return;

    if (selectedMode === "create") {

        $("formIcon").textContent = "+";
        $("formEyebrow").textContent = "HOST";
        $("formTitle").textContent = "Create your room";

        $("formDescription").textContent =
            "Choose your name and a unique room code.";

        $("roomHelp").textContent =
            "Share this code and your IP address with your friend.";

        $("actionBtn").textContent = "Create room →";

    } else {

        $("formIcon").textContent = "↗";
        $("formEyebrow").textContent = "GUEST";

        $("formTitle").textContent = "Join a room";

        $("formDescription").textContent =
            "Enter your name and the room code shared by your friend.";

        $("roomHelp").textContent =
            "You are connecting to the computer hosting this page.";

        $("actionBtn").textContent = "Join room →";
    }

    $("name").value = "";
    $("room").value = "";
    $("joinHint").textContent = "";

}


// ========================================
// SUBMIT ROOM
// ========================================

async function submitRoom() {

    const username = $("name").value.trim();
    const room = $("room").value.trim();

    if (!username) {
        showError("Please enter your name.");
        return;
    }

    if (username.length > 24) {
        showError("Name must be 24 characters or fewer.");
        return;
    }

    if (room.length < 3 || room.length > 24) {
        showError("Room code must contain 3-24 characters.");
        return;
    }

    const button = $("actionBtn");

    button.disabled = true;
    button.textContent = "Connecting...";

    try {

        const endpoint =
            mode === "create" ? "/api/create" : "/api/join";

        const response = await fetch(
            `${API_BASE}${endpoint}`,
            {
                method: "POST",

                headers: {
                    "Content-Type": "application/json"
                },

                body: JSON.stringify({
                    username,
                    room
                })
            }
        );

        const data = await response.json();

        if (!response.ok) {
            throw new Error(
                data.detail || "Unable to connect."
            );
        }

        await enterChat(data);

    } catch (error) {

        showError(error.message);

        button.disabled = false;

        button.textContent =
            mode === "create" ? "Create room →" : "Join room →";
    }
}


function showError(message) {

    $("joinHint").textContent = message;
    $("joinHint").style.color = "#ff7272";

}


// ========================================
// ENTER CHAT
// ========================================

async function enterChat(data) {

    token = data.token;
    myName = data.username;
    currentRoom = data.room;

    $("roomLabel").textContent = currentRoom;

    $("messages").innerHTML = "";

    await loadHistory();

    $("homeScreen").hidden = true;
    $("formScreen").hidden = true;
    $("chatScreen").hidden = false;

    connectSocket();
}


// ========================================
// LOAD HISTORY
// ========================================

async function loadHistory() {

    const response = await fetch(
        `${API_BASE}/api/history`,
        {
            headers: {
                Authorization: `Bearer ${token}`
            }
        }
    );

    const data = await response.json();

    if (!response.ok) {
        throw new Error(
            data.detail || "Could not load messages."
        );
    }

    (data.messages || []).forEach(addMessage);
}


// ========================================
// WEBSOCKET
// ========================================

function connectSocket() {

    const protocol =
        location.protocol === "https:" ? "wss:" : "ws:";

    const url =
        `${protocol}//${location.host}/ws?token=${encodeURIComponent(token)}`;

    socket = new WebSocket(url);

    socket.onopen = () => {

        $("connection").textContent = "Connected";
        $("connection").style.color = "var(--green)";

    };

    socket.onclose = () => {

        $("connection").textContent = "Disconnected";
        $("connection").style.color = "var(--red)";

    };

    socket.onerror = () => {

        $("connection").textContent = "Connection error";

    };

    socket.onmessage = event => {

        const data = JSON.parse(event.data);

        if (data.type === "message") {
            addMessage(data.message);
        }

        if (data.type === "system") {
            addSystem(data.text);
        }

        if (data.type === "presence") {
            renderUsers(data.users);
        }

        if (data.type === "typing") {
            showTyping(data.username, data.active);
        }
    };
}


// ========================================
// MESSAGES
// ========================================

function addSystem(text) {

    const element = document.createElement("div");

    element.className = "system-message";
    element.textContent = text;

    $("messages").appendChild(element);

    scrollMessages();
}


function addMessage(message) {

    const bubble = document.createElement("div");

    bubble.className =
        "bubble " +
        (message.username === myName ? "mine" : "");

    const sender = document.createElement("strong");

    sender.textContent = message.username;

    const content = document.createElement("div");

    if (message.kind === "file") {

        try {

            const file = JSON.parse(message.body);

            const link = document.createElement("a");

            link.href = "#";

            link.textContent =
                `📎 ${file.filename} (${formatBytes(file.size)})`;

            link.onclick = event => {

                event.preventDefault();

                downloadFile(file.file_id, file.filename);
            };

            content.appendChild(link);

        } catch {

            content.textContent = "File attachment";

        }

    } else {

        content.textContent = message.body;

    }

    const time = document.createElement("small");

    time.textContent =
        new Date(message.created_at * 1000)
            .toLocaleTimeString([], {
                hour: "2-digit",
                minute: "2-digit"
            });

    bubble.append(sender, content, time);

    $("messages").appendChild(bubble);

    scrollMessages();
}


function scrollMessages() {

    $("messages").scrollTop =
        $("messages").scrollHeight;

}


// ========================================
// ONLINE USERS
// ========================================

function renderUsers(users) {

    $("users").innerHTML = "";

    users.forEach(username => {

        const item = document.createElement("div");

        item.className = "user-item";

        item.textContent =
            username === myName
                ? `${username} (You)`
                : username;

        $("users").appendChild(item);
    });
}


// ========================================
// TYPING
// ========================================

function typingChanged() {

    sendTyping(true);

    clearTimeout(typingTimer);

    typingTimer = setTimeout(
        () => sendTyping(false),
        900
    );
}


function sendTyping(active) {

    if (socket && socket.readyState === WebSocket.OPEN) {

        socket.send(JSON.stringify({
            type: "typing",
            active
        }));

    }
}


function showTyping(username, active) {

    if (username === myName) return;

    $("typing").textContent = active
        ? `${username} is typing...`
        : "";
}


// ========================================
// SEND MESSAGE
// ========================================

function sendMessage() {

    const input = $("text");

    const message = input.value.trim();

    if (!message) return;

    if (!socket || socket.readyState !== WebSocket.OPEN) {

        alert("Not connected to the room.");

        return;
    }

    socket.send(JSON.stringify({
        type: "message",
        text: message
    }));

    input.value = "";

    sendTyping(false);
}


// ========================================
// FILE UPLOAD
// ========================================

async function sendFile() {

    const input = $("file");

    const file = input.files[0];

    if (!file) return;

    if (file.size > 15 * 1024 * 1024) {

        alert("Maximum file size is 15 MB.");

        input.value = "";

        return;
    }

    const form = new FormData();

    form.append("file", file);

    try {

        const response = await fetch(
            `${API_BASE}/api/upload`,
            {
                method: "POST",

                headers: {
                    Authorization: `Bearer ${token}`
                },

                body: form
            }
        );

        const data = await response.json();

        if (!response.ok) {
            throw new Error(data.detail || "Upload failed.");
        }

    } catch (error) {

        alert(error.message);

    } finally {

        input.value = "";
    }
}


// ========================================
// FILE DOWNLOAD
// ========================================

async function downloadFile(fileId, filename) {

    try {

        const response = await fetch(
            `${API_BASE}/api/files/${encodeURIComponent(fileId)}`,
            {
                headers: {
                    Authorization: `Bearer ${token}`
                }
            }
        );

        if (!response.ok) {
            throw new Error("Download failed.");
        }

        const blob = await response.blob();

        const url = URL.createObjectURL(blob);

        const link = document.createElement("a");

        link.href = url;
        link.download = filename;

        document.body.appendChild(link);

        link.click();

        link.remove();

        setTimeout(
            () => URL.revokeObjectURL(url),
            1000
        );

    } catch (error) {

        alert(error.message);
    }
}


// ========================================
// COPY ROOM CODE
// ========================================

async function copyRoomCode() {

    try {

        await navigator.clipboard.writeText(currentRoom);

        $("roomLabel").textContent = "Copied!";

        setTimeout(() => {
            $("roomLabel").textContent = currentRoom;
        }, 1200);

    } catch {

        alert("Room code: " + currentRoom);

    }
}


// ========================================
// LEAVE ROOM
// ========================================

function leaveRoom() {

    if (socket) {
        socket.close();
    }

    token = "";
    currentRoom = "";

    $("chatScreen").hidden = true;

    showMode("home");
}


// ========================================
// FILE SIZE
// ========================================

function formatBytes(bytes) {

    if (bytes < 1024) return bytes + " B";

    if (bytes < 1024 * 1024) {
        return (bytes / 1024).toFixed(1) + " KB";
    }

    return (bytes / (1024 * 1024)).toFixed(1) + " MB";
}


// ========================================
// START
// ========================================

loadNetworkInfo();

showMode("home");
