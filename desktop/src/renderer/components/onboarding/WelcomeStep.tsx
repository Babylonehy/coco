import glance from '../../../../assets/glance.png';
import PetMenuIcon from '../PetMenuIcon';
import ObservationBubble from '../ObservationBubble';

export default function WelcomeStep() {
  return (
    <div className="ob-welcome-features">
      <div className="coco-setup-panel coco-setup-panel-padded ob-feature-card">
        <div
          className="ob-feature-scene"
          role="img"
          aria-label="Coco Glance offering a proactive suggestion"
        >
          <img
            className="ob-feature-illustration"
            src={glance}
            alt=""
            draggable={false}
          />
          <div className="ob-feature-bubble" inert aria-hidden="true">
            <ObservationBubble
              bubble={{
                status: 'support_needed',
                phrase:
                  'Comparing options? I can pull the key differences into a table.',
                fadingOut: false,
                showHelpButton: true,
              }}
            />
          </div>
        </div>
        <div className="ob-feature-copy">
          <strong>Proactive suggestions</strong>
          <span>
            Coco Glance looks for useful next steps as your task changes.
            When it can identify a specific target, an arrow points to it.
          </span>
        </div>
      </div>
      <div className="coco-setup-panel coco-setup-panel-padded ob-feature-card">
        <div
          className="ob-feature-scene"
          role="img"
          aria-label="Coco Glance menu with Chat highlighted"
        >
          <img
            className="ob-feature-illustration"
            src={glance}
            alt=""
            draggable={false}
          />
          <div className="ob-feature-menu" aria-hidden="true">
            <div className="ob-feature-menu-active">
              <PetMenuIcon name="chat" />
              Chat
            </div>
            <div>
              <PetMenuIcon name="settings" />
              Settings
            </div>
            <div>
              <PetMenuIcon name="hide" />
              Hide
            </div>
          </div>
        </div>
        <div className="ob-feature-copy">
          <strong>A conversation away</strong>
          <span>
            Open chat from the avatar or menu-bar icon to ask Coco Glance for help.
          </span>
        </div>
      </div>
    </div>
  );
}
