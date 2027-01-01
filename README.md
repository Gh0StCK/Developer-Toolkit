Tell me thanks. 😊
<p><a href="https://github.com/sponsors/Gh0StCK"><img src="https://raw.githubusercontent.com/Gh0StCK/SimpleTabs/2f9604617e55f92054c161cd3006f90080cd0a44/.github/sponsor-button.svg" alt="Sponsor on GitHub" width="182" height="42"></a></p>

# 🧩 Developer Toolkit for Blender

**Developer Toolkit** is a convenient utility for Blender addon developers that allows you to:

- 🔹 Quickly add and track addons from local source folders  
- 🔁 Reload addons with automatic `.zip` packaging and reinstallation  
- ⚙️ Manage addon paths, module names, and activation states  
- 🧠 Reload multiple addons at once  
- ❌ Reload even if the addon has errors (skip `unregister`)  
- 🧼 Eliminate the need for manual zipping and reinstalling during development

---
**Refactor: simplify addon import workflow** (28.11.2025)

- Removed redundant intermediate popup window  
- Added a single operator that directly opens the file browser  
- Addon is now registered immediately after selecting `__init__.py`

**Fix: Improved Language Detection and UI Localization**

- The addon now correctly follows Blender's language settings: system locale is used only when the interface language is **Automatic** and translations are enabled.  
---

## 📦 Features

| 🔧 Feature             | 📝 Description                                                                 |
|------------------------|---------------------------------------------------------------------------------|
| ➕ **Add Addon**        | Enter the path and module name — the addon will be added to the list           |
| 🔁 **Reload Addon**     | Automatically creates a `.zip`, reinstalls and reactivates the addon           |
| ⚙️ **Auto Save**        | Optionally saves your `.blend` file before reloading                           |
| 🧼 **Clear Console**    | Clears the Python console before reload                                        |
| 🧠 **Batch Reloading**  | Reloads all selected addons with a single click                                |
| ✏️ **Edit Path & Name** | Easily rename or relocate the source directory                                 |
| 👁 **UI Refresh**       | Forces UI refresh to reflect changes immediately                               |
| ✅ **Active Status**    | Indicates whether the addon is currently active                                |

---

## 🧩 Compatibility

- ✅ Blender **5.1+**
- 🛠 Designed for local source-based addon development
- 💼 Works great with both single or multiple addon workflows

---

## 🚀 Installation

1. Use the contents of the `DeveloperToolkit/` subdirectory as the package root.
2. Create a ZIP with `__init__.py` and `blender_manifest.toml` at its top level.
3. In Blender, open Edit → Preferences → Add-ons → Install from Disk and select the ZIP.
4. Enable the checkbox for **Developer Toolkit**  
5. In the 3D Viewport: open **N-Panel > Dev tab**

---

## 📋 How to Use

### 🔹 Adding an Addon
- Click **Add Addon**
- Select the folder containing `__init__.py`
- The module name will be auto-detected based on the folder name (or enter it manually)
- Confirm — the addon will be added to the list

### 🔁 Reloading
- Click the **🔁 Reload** button  
- You may use **"Reload without unregistering"** to avoid unregister errors

---

## 🛠 Support & Feedback

Found a bug or have a suggestion?  
📬 Feel free to open an [issue](https://github.com/Gh0StCK/Developer-Toolkit/issues) or submit a pull request — contributions are welcome!

---

## 📜 License

**MIT License** — Free to use, modify, and distribute with attribution.
